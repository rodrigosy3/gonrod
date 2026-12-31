import calendar
import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import ValidationAppError
from app.core.time_utils import compute_business_date, to_local_datetime, utc_now
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.schemas import PendingYapePaymentItem, UnpaidOrderSummaryItem
from app.modules.catalog.schemas import TWO_PLACES
from app.modules.orders.service import PIZZA_CATEGORIES
from app.modules.reporting.formatter import format_daily_report
from app.modules.reporting.models import ReportDelivery
from app.modules.reporting.repository import ReportingRepository
from app.modules.reporting.schemas import (
    AvailableResellableItemDTO,
    BoxStockSnapshotDTO,
    DailyReportDTO,
    DeliveryType,
    DoughBatchSnapshotDTO,
    DoughStockSnapshotDTO,
    InternalConsumptionSummaryDTO,
    MonthlyDailyBreakdownItemDTO,
    MonthlyFinancialsDTO,
    MonthlyOperationsDTO,
    MonthlyPeriodDTO,
    MonthlyReportDTO,
    MonthlyWasteInformativeDTO,
    PendingInvoiceReminderDTO,
    RealHoursMetricsDTO,
    ResellableRecoveryDTO,
    TelegramDeliveryResponse,
    TopVarietyDTO,
    TrackedIngredientSnapshotDTO,
    WasteLogSummaryItemDTO,
    WasteSummaryDTO,
)
from app.modules.reporting.telegram_client import TelegramClient, TelegramDeliveryError
from app.modules.store.models import StorePause, StoreSession
from app.modules.store.repository import StoreRepository

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")
PAYMENT_METHODS = ("CASH", "YAPE", "BANK_TRANSFER", "CARD")
EXPENSE_CATEGORIES = ("INGREDIENTS", "PACKAGING", "UTILITIES", "SUPPLIES", "OTHER")


def _compute_paused_business_dates(
    *,
    start_date: date,
    end_date: date,
    pauses: list[StorePause],
    timezone: str,
    cutoff: time,
    now: datetime,
) -> set[date]:
    if not pauses:
        return set()
    tz = ZoneInfo(timezone)
    paused_dates: set[date] = set()
    current = start_date
    while current <= end_date:
        day_start = datetime.combine(current, cutoff, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        for pause in pauses:
            pause_start = to_local_datetime(pause.started_at, timezone=timezone)
            pause_end = (
                to_local_datetime(pause.ended_at, timezone=timezone)
                if pause.ended_at is not None
                else to_local_datetime(now, timezone=timezone)
            )
            if pause_start < day_end and pause_end > day_start:
                paused_dates.add(current)
                break
        current += timedelta(days=1)
    return paused_dates


def _compute_real_hours_metrics(
    *,
    sessions: list[StoreSession],
    paused_dates: set[date],
    timezone: str,
    cutoff: time,
) -> RealHoursMetricsDTO:
    excluded_auto_timeout = 0
    excluded_paused = 0
    open_shifted_minutes: list[float] = []
    close_shifted_minutes: list[float] = []
    durations_minutes: list[float] = []

    cutoff_minutes = cutoff.hour * 60 + cutoff.minute

    for s in sessions:
        if s.close_type == "AUTO_TIMEOUT":
            excluded_auto_timeout += 1
            continue
        if s.close_type != "MANUAL" or s.closed_at is None:
            continue
        if s.business_date in paused_dates:
            excluded_paused += 1
            continue

        open_local = to_local_datetime(s.opened_at, timezone=timezone)
        close_local = to_local_datetime(s.closed_at, timezone=timezone)

        open_min = open_local.hour * 60 + open_local.minute + open_local.second / 60.0
        close_min = close_local.hour * 60 + close_local.minute + close_local.second / 60.0

        # Shift relative to business_day_cutoff_time so post-midnight times average cleanly
        open_shifted = (open_min - cutoff_minutes) % 1440
        close_shifted = (close_min - cutoff_minutes) % 1440

        open_shifted_minutes.append(open_shifted)
        close_shifted_minutes.append(close_shifted)
        duration = max(0.0, (close_local - open_local).total_seconds() / 60.0)
        durations_minutes.append(duration)

    if not open_shifted_minutes:
        return RealHoursMetricsDTO(
            manual_sessions_count=0,
            excluded_auto_timeout_count=excluded_auto_timeout,
            excluded_paused_sessions_count=excluded_paused,
            avg_open_time_local=None,
            avg_close_time_local=None,
            avg_duration_minutes=None,
        )

    def _format_avg_shifted(values: list[float]) -> str:
        avg_shifted = sum(values) / len(values)
        total_min = int(round((avg_shifted + cutoff_minutes) % 1440)) % 1440
        return f"{total_min // 60:02d}:{total_min % 60:02d}"

    return RealHoursMetricsDTO(
        manual_sessions_count=len(open_shifted_minutes),
        excluded_auto_timeout_count=excluded_auto_timeout,
        excluded_paused_sessions_count=excluded_paused,
        avg_open_time_local=_format_avg_shifted(open_shifted_minutes),
        avg_close_time_local=_format_avg_shifted(close_shifted_minutes),
        avg_duration_minutes=round(sum(durations_minutes) / len(durations_minutes), 1),
    )


class ReportingService:
    """Deterministic SQL reporting (daily/monthly) and idempotent Telegram delivery."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        telegram_client: TelegramClient | None = None,
        settings: Settings | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session = session
        self._repo = ReportingRepository(session)
        self._store_repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._settings = settings or get_settings()
        self._telegram = telegram_client or TelegramClient(
            bot_token=self._settings.telegram_bot_token,
            chat_id=self._settings.telegram_chat_id,
            timeout_seconds=self._settings.telegram_timeout_seconds,
        )
        self._clock = clock

    async def get_daily_report(self, target_date: date | None = None) -> DailyReportDTO:
        """Build DailyReportDTO separating payments.business_date and orders.business_date."""
        biz_settings = await self._store_repo.ensure_default_settings()
        bdate = target_date or compute_business_date(
            self._clock(),
            timezone=biz_settings.timezone,
            cutoff=biz_settings.business_day_cutoff_time,
        )

        # Store session for opening_cash_amount (consistent with DailyCashSummaryResponse)
        store_session = await self._repo.get_latest_session_for_business_date(bdate)
        has_session_opened = store_session is not None
        opening_cash_amount = (
            Decimal(store_session.opening_cash_amount).quantize(TWO_PLACES)
            if store_session is not None
            else ZERO
        )
        default_opening_cash = Decimal(biz_settings.default_opening_cash).quantize(TWO_PLACES)

        # 1. Monetary block: payments.business_date == bdate & ACTIVE, expenses.business_date
        active_payments = await self._repo.list_active_payments_in_range(bdate, bdate)
        expenses = await self._repo.list_expenses_in_range(bdate, bdate)

        sales_by_method: dict[str, Decimal] = {m: ZERO for m in PAYMENT_METHODS}
        yape_verified_amount = ZERO
        yape_pending_amount = ZERO
        yape_change_given_total = ZERO

        pending_yape_order_ids: list[UUID] = []
        for payment, order in active_payments:
            if order.order_type == "INTERNAL_CONSUMPTION":
                continue
            amount = Decimal(payment.amount).quantize(TWO_PLACES)
            change_yape = Decimal(payment.change_via_yape).quantize(TWO_PLACES)
            if payment.payment_method in sales_by_method:
                sales_by_method[payment.payment_method] = (
                    sales_by_method[payment.payment_method] + amount
                ).quantize(TWO_PLACES)
            if payment.payment_method == "CASH":
                yape_change_given_total = (yape_change_given_total + change_yape).quantize(
                    TWO_PLACES
                )
            elif payment.payment_method == "YAPE":
                if payment.verification_status == "VERIFIED":
                    yape_verified_amount = (yape_verified_amount + amount).quantize(TWO_PLACES)
                else:
                    yape_pending_amount = (yape_pending_amount + amount).quantize(TWO_PLACES)
                    pending_yape_order_ids.append(order.id)

        total_sales = sum(sales_by_method.values(), ZERO).quantize(TWO_PLACES)

        expenses_by_method: dict[str, Decimal] = {m: ZERO for m in PAYMENT_METHODS}
        for exp in expenses:
            exp_amt = Decimal(exp.amount).quantize(TWO_PLACES)
            if exp.payment_method in expenses_by_method:
                expenses_by_method[exp.payment_method] = (
                    expenses_by_method[exp.payment_method] + exp_amt
                ).quantize(TWO_PLACES)

        expenses_total = sum(expenses_by_method.values(), ZERO).quantize(TWO_PLACES)
        expected_physical_cash = (
            opening_cash_amount
            + sales_by_method["CASH"]
            + yape_change_given_total
            - expenses_by_method["CASH"]
        ).quantize(TWO_PLACES)
        expected_net_yape = (
            (yape_verified_amount + yape_pending_amount)
            - yape_change_given_total
            - expenses_by_method["YAPE"]
        ).quantize(TWO_PLACES)
        net_operating_balance = (total_sales - expenses_total).quantize(TWO_PLACES)

        # 2. Pending & reconciliation block
        items_by_pending_yape_order: dict[UUID, list[str]] = defaultdict(list)
        if pending_yape_order_ids:
            for oi in await self._repo.list_order_items_for_orders(
                list(dict.fromkeys(pending_yape_order_ids))
            ):
                items_by_pending_yape_order[oi.order_id].append(
                    f"{oi.quantity}x {oi.item_name_snapshot}"
                )

        pending_yape_list = [
            PendingYapePaymentItem(
                payment_id=payment.id,
                order_id=order.id,
                order_number=order.order_number,
                created_at=payment.created_at,
                amount=Decimal(payment.amount).quantize(TWO_PLACES),
                items=items_by_pending_yape_order.get(order.id, []),
            )
            for payment, order in active_payments
            if order.order_type != "INTERNAL_CONSUMPTION"
            and payment.payment_method == "YAPE"
            and payment.verification_status == "PENDING"
        ]

        # 3. Operational block strictly by orders.business_date == bdate
        orders_of_day = await self._repo.list_orders_in_range(bdate, bdate)
        non_cancelled_orders = [
            o for o in orders_of_day if o.operational_status != "CANCELLED"
        ]
        order_map = {o.id: o for o in non_cancelled_orders}
        catalog_items = await self._repo.list_order_items_with_catalog_for_orders(
            list(order_map.keys())
        )

        pizzas_sold_by_size: dict[str, int] = {"PERSONAL": 0, "MEDIUM": 0, "FAMILIAR": 0}
        internal_items_count = 0
        internal_item_labels: list[str] = []

        for oi, variant, product in catalog_items:
            parent_order = order_map[oi.order_id]
            if parent_order.order_type == "INTERNAL_CONSUMPTION":
                internal_items_count += oi.quantity
                internal_item_labels.append(f"{oi.quantity}x {oi.item_name_snapshot}")
            elif product.category in PIZZA_CATEGORIES:
                if variant.size_code in pizzas_sold_by_size:
                    pizzas_sold_by_size[variant.size_code] += oi.quantity

        completed_orders_count = sum(
            1 for o in non_cancelled_orders if o.order_type != "INTERNAL_CONSUMPTION"
        )
        internal_orders_count = sum(
            1 for o in non_cancelled_orders if o.order_type == "INTERNAL_CONSUMPTION"
        )

        unpaid_candidates = [
            o
            for o in non_cancelled_orders
            if o.order_type != "INTERNAL_CONSUMPTION"
            and o.payment_status in {"PENDING", "PARTIAL"}
        ]
        paid_by_unpaid: dict[UUID, Decimal] = defaultdict(lambda: ZERO)
        if unpaid_candidates:
            for p in await self._repo.list_active_payments_for_orders(
                [o.id for o in unpaid_candidates]
            ):
                paid_by_unpaid[p.order_id] += Decimal(p.amount)

        unpaid_or_partial_orders = [
            UnpaidOrderSummaryItem(
                order_id=o.id,
                order_number=o.order_number,
                order_type=o.order_type,  # type: ignore[arg-type]
                operational_status=o.operational_status,  # type: ignore[arg-type]
                payment_status=o.payment_status,  # type: ignore[arg-type]
                customer_name=o.customer_name,
                total_amount=Decimal(o.total_amount).quantize(TWO_PLACES),
                amount_paid=paid_by_unpaid[o.id].quantize(TWO_PLACES),
                balance_due=max(
                    ZERO, Decimal(o.total_amount) - paid_by_unpaid[o.id]
                ).quantize(TWO_PLACES),
                created_at=o.created_at,
            )
            for o in unpaid_candidates
        ]

        available_resellables = [
            AvailableResellableItemDTO.model_validate(item)
            for item in await self._repo.list_available_resellables()
        ]
        pending_reminders = [
            PendingInvoiceReminderDTO.model_validate(rem)
            for rem in await self._repo.list_pending_invoice_reminders()
        ]

        # Waste logs (informative, excluded from cash)
        waste_logs = await self._repo.list_waste_logs_in_range(bdate, bdate)
        waste_by_type: dict[str, int] = defaultdict(int)
        waste_cost_total = ZERO
        waste_items: list[WasteLogSummaryItemDTO] = []
        for wl in waste_logs:
            waste_by_type[wl.waste_type] += 1
            est_cost = (
                Decimal(wl.estimated_cost).quantize(TWO_PLACES)
                if wl.estimated_cost is not None
                else None
            )
            if est_cost is not None:
                waste_cost_total = (waste_cost_total + est_cost).quantize(TWO_PLACES)
            waste_items.append(
                WasteLogSummaryItemDTO(
                    id=wl.id,
                    business_date=wl.business_date,
                    waste_type=wl.waste_type,
                    quantity=Decimal(wl.quantity),
                    estimated_cost=est_cost,
                    reason=wl.reason,
                    created_at=wl.created_at,
                )
            )

        # Inventory snapshots
        dough_stocks = await self._repo.list_dough_stocks()
        active_batches = await self._repo.list_active_dough_batches()
        batches_by_stock: dict[UUID, list[DoughBatchSnapshotDTO]] = defaultdict(list)
        soon_threshold = bdate + timedelta(days=1)
        for batch in active_batches:
            is_expired = batch.expires_at <= bdate
            expires_soon = (not is_expired) and (batch.expires_at <= soon_threshold)
            batches_by_stock[batch.dough_stock_id].append(
                DoughBatchSnapshotDTO(
                    id=batch.id,
                    produced_date=batch.produced_date,
                    expires_at=batch.expires_at,
                    remaining_qty=batch.remaining_qty,
                    is_expired=is_expired,
                    expires_soon=expires_soon,
                )
            )

        dough_snapshot = [
            DoughStockSnapshotDTO(
                id=d.id,
                size_code=d.size_code,
                name=d.name,
                current_stock=d.current_stock,
                min_stock_alert=d.min_stock_alert,
                has_low_stock=d.current_stock <= d.min_stock_alert,
                active_batches=batches_by_stock.get(d.id, []),
            )
            for d in dough_stocks
        ]
        box_snapshot = [
            BoxStockSnapshotDTO(
                id=b.id,
                size_code=b.size_code,
                name=b.name,
                current_stock=b.current_stock,
                min_stock_alert=b.min_stock_alert,
                has_low_stock=b.current_stock <= b.min_stock_alert,
            )
            for b in await self._repo.list_box_stocks()
        ]
        tracked_ingredients_snapshot = [
            TrackedIngredientSnapshotDTO(
                id=ing.id,
                name=ing.name,
                stock_unit=ing.stock_unit,
                current_stock=ing.current_stock,
                min_stock_alert=ing.min_stock_alert,
                notify_low_stock=ing.notify_low_stock,
                has_low_stock=(
                    ing.notify_low_stock and ing.current_stock <= ing.min_stock_alert
                ),
            )
            for ing in await self._repo.list_tracked_ingredients()
        ]

        return DailyReportDTO(
            business_date=bdate,
            has_session_opened=has_session_opened,
            opening_cash_amount=opening_cash_amount,
            default_opening_cash=default_opening_cash,
            sales_by_method=sales_by_method,
            total_sales=total_sales,
            yape_verified_amount=yape_verified_amount,
            yape_pending_amount=yape_pending_amount,
            yape_change_given_total=yape_change_given_total,
            expenses_by_method=expenses_by_method,
            expenses_total=expenses_total,
            expected_physical_cash=expected_physical_cash,
            expected_net_yape=expected_net_yape,
            net_operating_balance=net_operating_balance,
            pending_yape_list=pending_yape_list,
            unpaid_or_partial_orders=unpaid_or_partial_orders,
            available_resellable_items=available_resellables,
            pending_invoice_reminders=pending_reminders,
            completed_orders_count=completed_orders_count,
            pizzas_sold_by_size=pizzas_sold_by_size,
            internal_consumption_summary=InternalConsumptionSummaryDTO(
                orders_count=internal_orders_count,
                items_count=internal_items_count,
                items=internal_item_labels,
                total_amount=ZERO,
            ),
            waste_summary=WasteSummaryDTO(
                count=len(waste_items),
                by_type=dict(waste_by_type),
                estimated_cost_total=waste_cost_total,
                items=waste_items,
            ),
            dough_stocks_snapshot=dough_snapshot,
            box_stocks_snapshot=box_snapshot,
            tracked_ingredients_snapshot=tracked_ingredients_snapshot,
        )

    async def get_monthly_report(self, year: int, month: int) -> MonthlyReportDTO:
        """Build MonthlyReportDTO shared by REST and gonrod-mcp."""
        if year < 2020 or year > 2100 or month < 1 or month > 12:
            raise ValidationAppError("El periodo solicitado (year/month) no es válido.")

        biz_settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        start_date = date(year, month, 1)
        last_day = calendar.monthrange(year, month)[1]
        end_date = date(year, month, last_day)

        # 1. Financials strictly by payments.business_date & expenses.business_date
        active_payments = await self._repo.list_active_payments_in_range(start_date, end_date)
        expenses = await self._repo.list_expenses_in_range(start_date, end_date)
        orders = await self._repo.list_orders_in_range(start_date, end_date)

        sales_by_method: dict[str, Decimal] = {m: ZERO for m in PAYMENT_METHODS}
        sales_by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
        yape_change_total = ZERO

        for payment, order in active_payments:
            if order.order_type == "INTERNAL_CONSUMPTION":
                continue
            amount = Decimal(payment.amount).quantize(TWO_PLACES)
            if payment.payment_method in sales_by_method:
                sales_by_method[payment.payment_method] = (
                    sales_by_method[payment.payment_method] + amount
                ).quantize(TWO_PLACES)
            if payment.payment_method == "CASH":
                yape_change_total = (
                    yape_change_total + Decimal(payment.change_via_yape)
                ).quantize(TWO_PLACES)
            sales_by_day[payment.business_date] = (
                sales_by_day[payment.business_date] + amount
            ).quantize(TWO_PLACES)

        net_sales_collected = sum(sales_by_method.values(), ZERO).quantize(TWO_PLACES)

        expenses_by_category: dict[str, Decimal] = {c: ZERO for c in EXPENSE_CATEGORIES}
        expenses_by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
        for exp in expenses:
            amt = Decimal(exp.amount).quantize(TWO_PLACES)
            if exp.category in expenses_by_category:
                expenses_by_category[exp.category] = (
                    expenses_by_category[exp.category] + amt
                ).quantize(TWO_PLACES)
            expenses_by_day[exp.business_date] = (
                expenses_by_day[exp.business_date] + amt
            ).quantize(TWO_PLACES)

        expenses_total = sum(expenses_by_category.values(), ZERO).quantize(TWO_PLACES)
        net_cashflow = (net_sales_collected - expenses_total).quantize(TWO_PLACES)

        # 2. Operations strictly by orders.business_date
        gross_sales_before_discounts = ZERO
        discounts_granted_total = ZERO
        orders_by_type: dict[str, int] = {"DINE_IN": 0, "TAKEOUT": 0, "PICKUP": 0}
        orders_count_by_day: dict[date, int] = defaultdict(int)
        commercial_orders_map: dict[UUID, object] = {}
        internal_consumption_count = 0
        cancelled_orders_count = 0

        for order in orders:
            if order.operational_status == "CANCELLED":
                cancelled_orders_count += 1
                continue
            if order.order_type == "INTERNAL_CONSUMPTION":
                internal_consumption_count += 1
                continue
            commercial_orders_map[order.id] = order
            gross_sales_before_discounts = (
                gross_sales_before_discounts + Decimal(order.subtotal_amount)
            ).quantize(TWO_PLACES)
            discounts_granted_total = (
                discounts_granted_total + Decimal(order.discount_amount)
            ).quantize(TWO_PLACES)
            if order.order_type in orders_by_type:
                orders_by_type[order.order_type] += 1
            orders_count_by_day[order.business_date] += 1

        catalog_items = await self._repo.list_order_items_with_catalog_for_orders(
            list(commercial_orders_map.keys())
        )
        second_variant_ids = list(
            {
                oi.second_product_variant_id
                for oi, _, _ in catalog_items
                if oi.second_product_variant_id is not None
            }
        )
        second_names = await self._repo.get_product_names_by_variant_ids(second_variant_ids)

        pizzas_by_size: dict[str, int] = {"PERSONAL": 0, "MEDIUM": 0, "FAMILIAR": 0}
        variety_counter: Counter[str] = Counter()
        half_and_half_count = 0

        for oi, variant, product in catalog_items:
            if product.category not in PIZZA_CATEGORIES:
                continue
            if variant.size_code in pizzas_by_size:
                pizzas_by_size[variant.size_code] += oi.quantity
            if oi.second_product_variant_id is not None:
                half_and_half_count += oi.quantity
                second_name = second_names.get(oi.second_product_variant_id, "Mitad 2")
                variety_label = f"{product.name} / {second_name}"
            else:
                variety_label = product.name
            variety_counter[variety_label] += oi.quantity

        top_varieties = [
            TopVarietyDTO(name=name, quantity=qty)
            for name, qty in sorted(
                variety_counter.items(), key=lambda kv: (-kv[1], kv[0])
            )[:10]
        ]

        # Resellables recovered vs discarded
        resellables = await self._repo.list_resellables_in_range(start_date, end_date)
        recovered_sold_count = 0
        discarded_count = 0
        available_count = 0
        recovered_amount = ZERO
        for item in resellables:
            if item.status == "SOLD":
                recovered_sold_count += 1
                recovered_amount = (
                    recovered_amount + Decimal(item.suggested_price)
                ).quantize(TWO_PLACES)
            elif item.status == "DISCARDED":
                discarded_count += 1
            elif item.status == "AVAILABLE":
                available_count += 1

        resolved_total = recovered_sold_count + discarded_count
        recovery_rate_pct = (
            (Decimal(recovered_sold_count * 100) / Decimal(resolved_total)).quantize(TWO_PLACES)
            if resolved_total > 0
            else ZERO
        )

        # 3. Pauses, daily breakdown, and real hours metrics (excluding AUTO_TIMEOUT & pauses)
        tz = ZoneInfo(biz_settings.timezone)
        range_start_dt = datetime.combine(
            start_date - timedelta(days=1), time(0, 0), tzinfo=tz
        )
        range_end_dt = datetime.combine(
            end_date + timedelta(days=2), time(0, 0), tzinfo=tz
        )
        pauses = await self._repo.list_store_pauses_overlapping_range(
            range_start_dt, range_end_dt
        )
        paused_dates = _compute_paused_business_dates(
            start_date=start_date,
            end_date=end_date,
            pauses=pauses,
            timezone=biz_settings.timezone,
            cutoff=biz_settings.business_day_cutoff_time,
            now=now,
        )

        daily_breakdown: list[MonthlyDailyBreakdownItemDTO] = []
        cursor = start_date
        while cursor <= end_date:
            daily_breakdown.append(
                MonthlyDailyBreakdownItemDTO(
                    business_date=cursor,
                    net_sales_collected=sales_by_day[cursor],
                    expenses_total=expenses_by_day[cursor],
                    orders_count=orders_count_by_day[cursor],
                    was_paused=cursor in paused_dates,
                )
            )
            cursor += timedelta(days=1)

        sessions = await self._repo.list_store_sessions_in_range(start_date, end_date)
        real_hours_metrics = _compute_real_hours_metrics(
            sessions=sessions,
            paused_dates=paused_dates,
            timezone=biz_settings.timezone,
            cutoff=biz_settings.business_day_cutoff_time,
        )

        # 4. Waste informative total (separate from cashflow)
        waste_logs = await self._repo.list_waste_logs_in_range(start_date, end_date)
        waste_by_type: dict[str, int] = defaultdict(int)
        waste_cost_total = ZERO
        for wl in waste_logs:
            waste_by_type[wl.waste_type] += 1
            if wl.estimated_cost is not None:
                waste_cost_total = (waste_cost_total + Decimal(wl.estimated_cost)).quantize(
                    TWO_PLACES
                )

        return MonthlyReportDTO(
            period=MonthlyPeriodDTO(
                year=year,
                month=month,
                start_date=start_date,
                end_date=end_date,
            ),
            financials=MonthlyFinancialsDTO(
                gross_sales_before_discounts=gross_sales_before_discounts,
                discounts_granted_total=discounts_granted_total,
                net_sales_collected=net_sales_collected,
                sales_by_method=sales_by_method,
                yape_change_total=yape_change_total,
                expenses_by_category=expenses_by_category,
                expenses_total=expenses_total,
                net_cashflow=net_cashflow,
            ),
            operations=MonthlyOperationsDTO(
                total_orders=len(commercial_orders_map),
                orders_by_type=orders_by_type,
                top_varieties=top_varieties,
                pizzas_by_size=pizzas_by_size,
                half_and_half_count=half_and_half_count,
                internal_consumption_count=internal_consumption_count,
                cancelled_orders_count=cancelled_orders_count,
                resellable_recovered_vs_discarded=ResellableRecoveryDTO(
                    recovered_sold_count=recovered_sold_count,
                    discarded_count=discarded_count,
                    available_count=available_count,
                    recovered_amount=recovered_amount,
                    recovery_rate_pct=recovery_rate_pct,
                ),
            ),
            daily_breakdown=daily_breakdown,
            real_hours_metrics=real_hours_metrics,
            waste_informative_total=MonthlyWasteInformativeDTO(
                count=len(waste_logs),
                by_type=dict(waste_by_type),
                estimated_cost_total=waste_cost_total,
            ),
        )

    async def deliver_telegram_message(
        self,
        *,
        delivery_type: DeliveryType,
        business_date: date,
        slot_key: str,
        message_text: str,
        now: datetime | None = None,
    ) -> ReportDelivery | None:
        """Atomically claim a delivery slot, send outbound Telegram message, and persist status."""
        effective_now = now or self._clock()
        try:
            claimed = await self._repo.claim_delivery(
                delivery_type=delivery_type,
                business_date=business_date,
                slot_key=slot_key,
                now=effective_now,
            )
            if claimed is None:
                await self._session.commit()
                return None
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception(
                "Failed to claim report_delivery (%s, %s, %s).",
                delivery_type,
                business_date,
                slot_key,
            )
            raise

        try:
            message_id = await self._telegram.send_message(message_text)
        except TelegramDeliveryError as exc:
            error_msg = str(exc)
            try:
                failed = await self._repo.mark_delivery_failed(
                    claimed.id, error_detail=error_msg
                )
                await self._session.commit()
                return failed
            except Exception:
                await self._session.rollback()
                logger.exception("Failed to persist FAILED status on report_delivery.")
                raise
        except Exception as exc:
            error_msg = f"Error inesperado al enviar a Telegram ({type(exc).__name__})."
            logger.exception("Unexpected error during outbound Telegram delivery.")
            try:
                failed = await self._repo.mark_delivery_failed(
                    claimed.id, error_detail=error_msg
                )
                await self._session.commit()
                return failed
            except Exception:
                await self._session.rollback()
                raise

        try:
            sent = await self._repo.mark_delivery_sent(
                claimed.id,
                telegram_message_id=message_id or None,
                sent_at=self._clock(),
            )
            await self._session.commit()
            return sent
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to persist SENT status on report_delivery.")
            raise

    async def send_manual_daily_telegram(
        self,
        *,
        target_date: date | None,
        actor: CurrentUserDTO,
    ) -> TelegramDeliveryResponse:
        """Send an on-demand daily report to Telegram with a unique MANUAL_<uuid> slot_key."""
        biz_settings = await self._store_repo.ensure_default_settings()
        report = await self.get_daily_report(target_date=target_date)
        message_text = format_daily_report(report, timezone=biz_settings.timezone)
        slot_key = f"MANUAL_{uuid4()}"

        delivery = await self.deliver_telegram_message(
            delivery_type="DAILY_SCHEDULED",
            business_date=report.business_date,
            slot_key=slot_key,
            message_text=message_text,
        )
        assert delivery is not None

        try:
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="REPORT_DAILY_MANUAL_SENT",
                entity_type="report_delivery",
                entity_id=delivery.id,
                details={
                    "business_date": report.business_date.isoformat(),
                    "slot_key": slot_key,
                    "status": delivery.status,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to record audit log for manual daily report delivery.")
            raise

        return TelegramDeliveryResponse.model_validate(delivery)
