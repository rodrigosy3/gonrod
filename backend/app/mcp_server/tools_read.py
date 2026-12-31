from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from fastmcp import FastMCP

from app.core.exceptions import ValidationAppError
from app.core.time_utils import to_local_datetime
from app.mcp_server.server import (
    ALL_STAFF_ROLES,
    CASH_OPERATOR_ROLES,
    MANAGER_ROLES,
    get_mcp_clock,
    get_mcp_ws_manager,
    mcp_tool_guard,
    open_mcp_session,
    require_mcp_roles,
)
from app.modules.billing_reminders.service import BillingReminderService
from app.modules.cash.service import CashService
from app.modules.catalog.schemas import TWO_PLACES
from app.modules.inventory.service import InventoryService
from app.modules.lookup.service import LookupService
from app.modules.orders.service import OrderService
from app.modules.reporting.service import ReportingService
from app.modules.store.service import StoreService

VALID_PAYMENT_STATUSES = frozenset({"PENDING", "PARTIAL", "PAID"})


def parse_optional_business_date(raw_date: str | None) -> date | None:
    if raw_date is None:
        return None
    cleaned = raw_date.strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationAppError(
            "business_date debe tener formato ISO YYYY-MM-DD."
        ) from exc


def parse_positive_money(raw_amount: str, *, field_name: str = "amount") -> Decimal:
    cleaned = (raw_amount or "").strip()
    try:
        val = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ValidationAppError(f"{field_name} debe ser un monto decimal válido.") from exc
    if not val.is_finite() or val <= Decimal("0.00"):
        raise ValidationAppError(f"{field_name} debe ser mayor a 0.")
    quantized = val.quantize(TWO_PLACES)
    if quantized != val and (val * 100) % 1 != 0:
        raise ValidationAppError(f"{field_name} admite como máximo 2 decimales.")
    return quantized


@mcp_tool_guard
async def get_store_and_daily_cash_summary(
    business_date: str | None = None,
) -> dict[str, Any]:
    """Estado actual de tienda/pausa y cuadre diario de caja por payments.business_date."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    target_date = parse_optional_business_date(business_date)
    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        cash_service = CashService(session, websocket_manager=ws_mgr, clock=clock)
        store_status = await store_service.get_status()
        daily_summary = await cash_service.get_daily_summary(target_date=target_date)

    return {
        "store_status": store_status.model_dump(mode="json"),
        "daily_cash_summary": daily_summary.model_dump(mode="json"),
    }


@mcp_tool_guard
async def get_inventory_status() -> dict[str, Any]:
    """Stock de masas + lotes FIFO, cajas, ingredientes rastreados (queso en g) y pool AVAILABLE."""
    require_mcp_roles(*ALL_STAFF_ROLES)
    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        inventory_service = InventoryService(session, websocket_manager=ws_mgr, clock=clock)
        order_service = OrderService(session, websocket_manager=ws_mgr, clock=clock)
        summary = await inventory_service.get_summary()
        available_resellables = await order_service.list_resellables(status="AVAILABLE")

    return {
        "inventory": summary.model_dump(mode="json"),
        "available_resellable_items": [
            item.model_dump(mode="json") for item in available_resellables
        ],
    }


@mcp_tool_guard
async def list_active_orders(
    business_date: str | None = None,
    order_number: int | None = None,
    payment_status: str | None = None,
) -> dict[str, Any]:
    """Lista pedidos activos (no anulados) del turno, pendientes de pago o por #ticket."""
    require_mcp_roles(*ALL_STAFF_ROLES)
    parsed_date = parse_optional_business_date(business_date)

    if order_number is not None and order_number <= 0:
        raise ValidationAppError("order_number debe ser un entero positivo.")

    normalized_payment_status: str | None = None
    if payment_status is not None and payment_status.strip():
        normalized_payment_status = payment_status.strip().upper()
        if normalized_payment_status not in VALID_PAYMENT_STATUSES:
            raise ValidationAppError(
                "payment_status debe ser uno de: PENDING, PARTIAL, PAID."
            )

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        order_service = OrderService(session, websocket_manager=ws_mgr, clock=clock)
        effective_date = parsed_date or (await store_service.get_status()).business_date
        orders = await order_service.list_orders(
            business_date=effective_date,
            order_number=order_number,
            payment_status=normalized_payment_status,
        )

    active_orders = [o for o in orders if o.operational_status != "CANCELLED"]
    return {
        "business_date": effective_date.isoformat(),
        "count": len(active_orders),
        "orders": [o.model_dump(mode="json") for o in active_orders],
    }


@mcp_tool_guard
async def find_payments_for_yape_reconciliation(
    amount: str,
    business_date: str | None = None,
) -> dict[str, Any]:
    """Busca pagos ACTIVE del monto exacto en YAPE PENDING o CASH sin vuelto Yape para conciliar."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    target_amount = parse_positive_money(amount, field_name="amount")
    target_date = parse_optional_business_date(business_date)
    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        cash_service = CashService(session, websocket_manager=ws_mgr, clock=clock)
        biz_settings = await store_service.get_settings()
        daily_summary = await cash_service.get_daily_summary(target_date=target_date)

    candidates: list[dict[str, Any]] = []
    for pending in daily_summary.pending_yape_payments:
        if Decimal(pending.amount).quantize(TWO_PLACES) == target_amount:
            local_dt = to_local_datetime(pending.created_at, timezone=biz_settings.timezone)
            candidates.append(
                {
                    "payment_id": str(pending.payment_id),
                    "order_id": str(pending.order_id),
                    "order_number": pending.order_number,
                    "formatted_order_number": f"#{pending.order_number}",
                    "created_at": pending.created_at.isoformat(),
                    "local_time": local_dt.strftime("%H:%M:%S"),
                    "amount": f"{Decimal(pending.amount):.2f}",
                    "payment_method": "YAPE",
                    "verification_status": "PENDING",
                    "candidate_type": "VERIFY_PENDING_YAPE",
                    "items": list(pending.items),
                }
            )

    for cash_item in daily_summary.reclassifiable_cash_payments:
        if Decimal(cash_item.amount).quantize(TWO_PLACES) == target_amount:
            local_dt = to_local_datetime(cash_item.created_at, timezone=biz_settings.timezone)
            candidates.append(
                {
                    "payment_id": str(cash_item.payment_id),
                    "order_id": str(cash_item.order_id),
                    "order_number": cash_item.order_number,
                    "formatted_order_number": f"#{cash_item.order_number}",
                    "created_at": cash_item.created_at.isoformat(),
                    "local_time": local_dt.strftime("%H:%M:%S"),
                    "amount": f"{Decimal(cash_item.amount):.2f}",
                    "payment_method": "CASH",
                    "verification_status": "NOT_APPLICABLE",
                    "candidate_type": "RECLASSIFY_CASH_TO_YAPE",
                    "items": list(cash_item.items),
                }
            )

    candidates.sort(key=lambda item: str(item["created_at"]))
    return {
        "business_date": daily_summary.business_date.isoformat(),
        "amount": f"{target_amount:.2f}",
        "count": len(candidates),
        "candidates": candidates,
    }


@mcp_tool_guard
async def list_pending_invoice_reminders() -> dict[str, Any]:
    """Lista los recordatorios de boletas y facturas SUNAT en estado PENDING."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    clock = get_mcp_clock()

    async with open_mcp_session() as session:
        service = BillingReminderService(session, clock=clock)
        reminders = await service.list_reminders(status="PENDING")

    return {
        "count": len(reminders),
        "reminders": [item.model_dump(mode="json") for item in reminders],
    }


@mcp_tool_guard
async def lookup_customer_document(
    document_type: str,
    document_number: str,
) -> dict[str, Any]:
    """Consulta DNI o RUC mediante LookupService (caché PostgreSQL + proxy Decolecta)."""
    require_mcp_roles(*ALL_STAFF_ROLES)
    clock = get_mcp_clock()

    async with open_mcp_session() as session:
        lookup_service = LookupService(session, clock=clock)
        result = await lookup_service.resolve_document(
            document_type,
            document_number,
            commit=True,
        )

    return result.model_dump(mode="json")


@mcp_tool_guard
async def get_monthly_report(year: int, month: int) -> dict[str, Any]:
    """Obtiene el Reporte Mensual SQL determinista completo para el periodo solicitado."""
    require_mcp_roles(*MANAGER_ROLES)
    clock = get_mcp_clock()

    async with open_mcp_session() as session:
        reporting_service = ReportingService(session, clock=clock)
        report = await reporting_service.get_monthly_report(year=year, month=month)

    return report.model_dump(mode="json")


def register_read_tools(server: FastMCP) -> None:
    server.tool(get_store_and_daily_cash_summary)
    server.tool(get_inventory_status)
    server.tool(list_active_orders)
    server.tool(find_payments_for_yape_reconciliation)
    server.tool(list_pending_invoice_reminders)
    server.tool(lookup_customer_document)
    server.tool(get_monthly_report)
