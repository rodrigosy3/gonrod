from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from html import escape

from app.core.time_utils import to_local_datetime
from app.modules.catalog.models import Ingredient
from app.modules.inventory.models import BoxStock, DoughBatch, DoughStock
from app.modules.reporting.schemas import DailyReportDTO, MonthlyReportDTO


def _fmt_money(amount: Decimal) -> str:
    return f"S/ {amount:.2f}"


def format_daily_report(
    report: DailyReportDTO,
    *,
    timezone: str = "America/Lima",
) -> str:
    """Format DailyReportDTO as an HTML-safe Telegram message."""
    lines: list[str] = [
        f"<b>Reporte Diario — {report.business_date.isoformat()}</b>",
        "",
        "<b>1. Resumen Monetario (Caja del día)</b>",
        f"• Caja inicial: {_fmt_money(report.opening_cash_amount)}",
        f"• Ventas totales: {_fmt_money(report.total_sales)}",
        f"  - Efectivo: {_fmt_money(report.sales_by_method.get('CASH', Decimal('0.00')))}",
        f"  - Yape verificado: {_fmt_money(report.yape_verified_amount)}",
        f"  - Yape pendiente: {_fmt_money(report.yape_pending_amount)}",
        "  - Transferencia: "
        f"{_fmt_money(report.sales_by_method.get('BANK_TRANSFER', Decimal('0.00')))}",
        f"  - Tarjeta: {_fmt_money(report.sales_by_method.get('CARD', Decimal('0.00')))}",
        f"• Vuelto dado por Yape: {_fmt_money(report.yape_change_given_total)}",
        f"• Egresos totales: {_fmt_money(report.expenses_total)}",
        f"• Efectivo físico esperado: <b>{_fmt_money(report.expected_physical_cash)}</b>",
        f"• Yape neto esperado: <b>{_fmt_money(report.expected_net_yape)}</b>",
        f"• Balance operativo neto: <b>{_fmt_money(report.net_operating_balance)}</b>",
    ]

    lines.append("")
    lines.append("<b>2. Pendientes y Conciliación</b>")
    if report.pending_yape_list:
        lines.append(f"• Yapes pendientes de verificación ({len(report.pending_yape_list)}):")
        for item in report.pending_yape_list:
            local_time = to_local_datetime(item.created_at, timezone=timezone).strftime("%H:%M")
            lines.append(f"  - #{item.order_number} ({local_time}): {_fmt_money(item.amount)}")
    else:
        lines.append("• Yapes pendientes: ninguno")

    if report.unpaid_or_partial_orders:
        lines.append(f"• Pedidos pendientes/parciales ({len(report.unpaid_or_partial_orders)}):")
        for order in report.unpaid_or_partial_orders:
            cname = escape(order.customer_name or "Sin nombre")
            lines.append(
                f"  - #{order.order_number} ({cname}, {order.payment_status}): "
                f"saldo {_fmt_money(order.balance_due)}"
            )
    else:
        lines.append("• Pedidos pendientes/parciales: ninguno")

    if report.available_resellable_items:
        lines.append(
            f"• Pizzas disponibles en pool revendible ({len(report.available_resellable_items)}):"
        )
        for r in report.available_resellable_items:
            desc = escape(r.item_description_snapshot)
            lines.append(f"  - [{r.size_code}] {desc} ({_fmt_money(r.suggested_price)})")
    else:
        lines.append("• Pool revendible disponible: vacío")

    if report.pending_invoice_reminders:
        lines.append(
            f"• Recordatorios SUNAT pendientes ({len(report.pending_invoice_reminders)}):"
        )
        for rem in report.pending_invoice_reminders:
            cname = escape(rem.customer_name)
            doc = escape(rem.customer_document_number)
            lines.append(
                f"  - {rem.document_type} {doc} ({cname}): {_fmt_money(rem.amount)}"
            )
    else:
        lines.append("• Recordatorios SUNAT pendientes: ninguno")

    lines.append("")
    lines.append("<b>3. Operación e Inventario</b>")
    pizzas = report.pizzas_sold_by_size
    lines.append(f"• Pedidos comerciales: {report.completed_orders_count}")
    lines.append(
        "• Pizzas vendidas: "
        f"Personal {pizzas.get('PERSONAL', 0)} | "
        f"Mediana {pizzas.get('MEDIUM', 0)} | "
        f"Familiar {pizzas.get('FAMILIAR', 0)}"
    )
    lines.append(
        f"• Consumo propio: {report.internal_consumption_summary.orders_count} pedido(s), "
        f"{report.internal_consumption_summary.items_count} ítem(s) (S/ 0.00)"
    )
    lines.append(
        f"• Mermas informativas: {report.waste_summary.count} registro(s) "
        f"(costo ref. {_fmt_money(report.waste_summary.estimated_cost_total)})"
    )

    if report.dough_stocks_snapshot:
        dough_parts = [
            f"{escape(d.name)}: {d.current_stock}" for d in report.dough_stocks_snapshot
        ]
        lines.append("• Masas: " + " | ".join(dough_parts))
    if report.box_stocks_snapshot:
        box_parts = [f"{escape(b.name)}: {b.current_stock}" for b in report.box_stocks_snapshot]
        lines.append("• Cajas: " + " | ".join(box_parts))
    if report.tracked_ingredients_snapshot:
        ing_parts = [
            f"{escape(i.name)}: {i.current_stock} {escape(i.stock_unit)}"
            for i in report.tracked_ingredients_snapshot
        ]
        lines.append("• Ingredientes: " + " | ".join(ing_parts))

    return "\n".join(lines)


def format_monthly_report(report: MonthlyReportDTO) -> str:
    """Format MonthlyReportDTO as an HTML-safe Telegram summary message."""
    p = report.period
    f = report.financials
    o = report.operations
    h = report.real_hours_metrics
    w = report.waste_informative_total
    resell = o.resellable_recovered_vs_discarded

    lines: list[str] = [
        f"<b>Reporte Mensual — {p.year:04d}-{p.month:02d}</b>",
        f"Periodo: {p.start_date.isoformat()} al {p.end_date.isoformat()}",
        "",
        "<b>1. Finanzas (Flujo de Caja)</b>",
        f"• Venta bruta (antes de descuentos): {_fmt_money(f.gross_sales_before_discounts)}",
        f"• Descuentos otorgados: {_fmt_money(f.discounts_granted_total)}",
        f"• Venta neta cobrada: <b>{_fmt_money(f.net_sales_collected)}</b>",
        f"  - Efectivo: {_fmt_money(f.sales_by_method.get('CASH', Decimal('0.00')))}",
        f"  - Yape: {_fmt_money(f.sales_by_method.get('YAPE', Decimal('0.00')))}",
        f"  - Transferencia: {_fmt_money(f.sales_by_method.get('BANK_TRANSFER', Decimal('0.00')))}",
        f"  - Tarjeta: {_fmt_money(f.sales_by_method.get('CARD', Decimal('0.00')))}",
        f"• Vueltos por Yape: {_fmt_money(f.yape_change_total)}",
        f"• Egresos totales: {_fmt_money(f.expenses_total)}",
        f"• Flujo de caja neto: <b>{_fmt_money(f.net_cashflow)}</b>",
        "",
        "<b>2. Operación</b>",
        f"• Pedidos comerciales: {o.total_orders} "
        f"(Salón {o.orders_by_type.get('DINE_IN', 0)} | "
        f"Para llevar {o.orders_by_type.get('TAKEOUT', 0)} | "
        f"Recojo {o.orders_by_type.get('PICKUP', 0)})",
        f"• Pizzas por tamaño: Personal {o.pizzas_by_size.get('PERSONAL', 0)} | "
        f"Mediana {o.pizzas_by_size.get('MEDIUM', 0)} | "
        f"Familiar {o.pizzas_by_size.get('FAMILIAR', 0)}",
        f"• Mitad y Mitad: {o.half_and_half_count} | "
        f"Consumo propio: {o.internal_consumption_count} | "
        f"Cancelados: {o.cancelled_orders_count}",
        f"• Pool revendible: {resell.recovered_sold_count} recuperadas "
        f"({_fmt_money(resell.recovered_amount)}) vs {resell.discarded_count} descartadas "
        f"({resell.recovery_rate_pct:.2f}%)",
        "",
        "<b>3. Horario Real y Mermas</b>",
        f"• Sesiones manuales analizadas: {h.manual_sessions_count} "
        f"(excluidas AUTO_TIMEOUT: {h.excluded_auto_timeout_count})",
        f"• Promedio apertura / cierre: {h.avg_open_time_local or '-'} / "
        f"{h.avg_close_time_local or '-'}",
        f"• Mermas informativas: {w.count} registro(s) "
        f"(costo ref. {_fmt_money(w.estimated_cost_total)})",
    ]
    return "\n".join(lines)


def format_negative_stock_alert(
    business_date: date,
    *,
    doughs: Sequence[DoughStock],
    boxes: Sequence[BoxStock],
    ingredients: Sequence[Ingredient],
) -> str:
    lines = [f"<b>Alerta de Stock Negativo — {business_date.isoformat()}</b>"]
    for d in doughs:
        lines.append(f"• Masa {escape(d.name)}: <b>{d.current_stock}</b>")
    for b in boxes:
        lines.append(f"• Caja {escape(b.name)}: <b>{b.current_stock}</b>")
    for i in ingredients:
        lines.append(
            f"• Ingrediente {escape(i.name)}: <b>{i.current_stock} {escape(i.stock_unit)}</b>"
        )
    lines.append("Regularizar producción o inventario en la PWA.")
    return "\n".join(lines)


def format_dough_expiry_alert(
    business_date: date,
    *,
    batches: Sequence[tuple[DoughBatch, str]],
) -> str:
    lines = [f"<b>Alerta de Lotes de Masa por Revisar — {business_date.isoformat()}</b>"]
    for batch, stock_name in batches:
        lines.append(
            f"• {escape(stock_name)} — prod. {batch.produced_date.isoformat()}, "
            f"vence {batch.expires_at.isoformat()}, restante: <b>{batch.remaining_qty}</b>"
        )
    lines.append("Extender vida útil o descartar los lotes vencidos en Inventario.")
    return "\n".join(lines)


def format_low_box_alert(
    business_date: date,
    *,
    boxes: Sequence[BoxStock],
) -> str:
    lines = [f"<b>Alerta de Stock Bajo de Cajas — {business_date.isoformat()}</b>"]
    for b in boxes:
        lines.append(
            f"• {escape(b.name)}: <b>{b.current_stock}</b> (mínimo {b.min_stock_alert})"
        )
    return "\n".join(lines)


def format_low_ingredient_alert(
    business_date: date,
    *,
    ingredient: Ingredient,
) -> str:
    return "\n".join(
        [
            f"<b>Alerta de Stock Bajo de Ingrediente — {business_date.isoformat()}</b>",
            f"• {escape(ingredient.name)}: <b>{ingredient.current_stock} "
            f"{escape(ingredient.stock_unit)}</b> "
            f"(mínimo {ingredient.min_stock_alert} {escape(ingredient.stock_unit)})",
        ]
    )
