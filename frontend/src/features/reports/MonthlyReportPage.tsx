import { useCallback, useEffect, useRef, useState } from 'react';
import { Printer, RefreshCw, Send } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { reportsApi } from '../../api/reportsApi';
import type { MonthlyReportDTO } from '../../api/types';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
} from '../../components/ui';
import { useAuth } from '../auth/AuthContext';
import './reportPrintA4.css';

const DYNAMIC_PRINT_PAGE_STYLE_ID = 'gonrod-dynamic-print-page';
const PRINT_JOB_ATTR = 'data-gonrod-print-job';
const FOCUS_FALLBACK_DELAY_MS = 250;

const MONTH_NAMES = [
  'Enero',
  'Febrero',
  'Marzo',
  'Abril',
  'Mayo',
  'Junio',
  'Julio',
  'Agosto',
  'Septiembre',
  'Octubre',
  'Noviembre',
  'Diciembre',
];

const PAYMENT_METHOD_LABELS: Record<string, string> = {
  CASH: 'Efectivo',
  YAPE: 'Yape',
  CARD: 'Tarjeta',
  BANK_TRANSFER: 'Transferencia',
};

const EXPENSE_CATEGORY_LABELS: Record<string, string> = {
  INGREDIENTS: 'Insumos',
  PACKAGING: 'Empaques',
  UTILITIES: 'Servicios',
  SUPPLIES: 'Útiles / Limpieza',
  OTHER: 'Otros',
};

const ORDER_TYPE_LABELS: Record<string, string> = {
  DINE_IN: 'Mesa',
  TAKEOUT: 'Para llevar',
  PICKUP: 'Recojo',
  INTERNAL_CONSUMPTION: 'Consumo interno',
};

const SIZE_LABELS: Record<string, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

function applyA4PrintPageRule(jobToken: string): void {
  let styleEl = document.getElementById(DYNAMIC_PRINT_PAGE_STYLE_ID);
  if (!styleEl) {
    styleEl = document.createElement('style');
    styleEl.id = DYNAMIC_PRINT_PAGE_STYLE_ID;
    document.head.appendChild(styleEl);
  }
  styleEl.setAttribute(PRINT_JOB_ATTR, jobToken);
  styleEl.textContent = '@page { size: A4 portrait; margin: 12mm; }';
}

function clearDynamicPrintPageRule(jobToken?: string): void {
  const styleEl = document.getElementById(DYNAMIC_PRINT_PAGE_STYLE_ID);
  if (!styleEl) {
    return;
  }
  if (jobToken && styleEl.getAttribute(PRINT_JOB_ATTR) !== jobToken) {
    return;
  }
  styleEl.remove();
}

export function MonthlyReportPage() {
  const { user } = useAuth();
  const now = new Date();
  const [year, setYear] = useState<number>(now.getFullYear());
  const [month, setMonth] = useState<number>(now.getMonth() + 1);
  const [report, setReport] = useState<MonthlyReportDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [telegramSending, setTelegramSending] = useState(false);
  const [telegramMessage, setTelegramMessage] = useState<string | null>(null);
  const fallbackTimerRef = useRef<number | null>(null);
  const activeDetachRef = useRef<(() => void) | null>(null);
  const activeJobTokenRef = useRef<string | null>(null);
  const jobSeqRef = useRef(0);

  const clearFallbackTimer = useCallback(() => {
    if (fallbackTimerRef.current !== null) {
      window.clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
  }, []);

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await reportsApi.getMonthlyReport(year, month);
      setReport(data);
    } catch (err) {
      console.error('[MonthlyReportPage] Failed to load monthly report:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar el reporte mensual.',
      );
    } finally {
      setLoading(false);
    }
  }, [year, month]);

  useEffect(() => {
    void loadReport();
  }, [loadReport]);

  useEffect(() => {
    return () => {
      activeDetachRef.current?.();
      clearFallbackTimer();
      const jobToken = activeJobTokenRef.current;
      if (jobToken && document.body.getAttribute(PRINT_JOB_ATTR) === jobToken) {
        document.body.classList.remove('printing-report-a4');
        document.body.removeAttribute(PRINT_JOB_ATTR);
        clearDynamicPrintPageRule(jobToken);
        activeJobTokenRef.current = null;
      }
    };
  }, [clearFallbackTimer]);

  const handlePrintA4 = () => {
    // Cancel any leftover listeners/timers from a previous A4 print job
    activeDetachRef.current?.();
    clearFallbackTimer();

    jobSeqRef.current += 1;
    const jobToken = `report-a4-${Date.now()}-${jobSeqRef.current}`;
    activeJobTokenRef.current = jobToken;

    document.body.setAttribute(PRINT_JOB_ATTR, jobToken);
    document.body.classList.remove('printing-thermal-58mm');
    document.body.classList.add('printing-report-a4');
    applyA4PrintPageRule(jobToken);

    let cleanedUp = false;

    const detach = () => {
      clearFallbackTimer();
      window.removeEventListener('afterprint', cleanup);
      window.removeEventListener('focus', handleWindowFocus);
      if (activeDetachRef.current === detach) {
        activeDetachRef.current = null;
      }
    };

    const cleanup = () => {
      if (cleanedUp) {
        return;
      }
      cleanedUp = true;
      detach();
      // Preserve print DOM state if another print job already took ownership
      if (document.body.getAttribute(PRINT_JOB_ATTR) !== jobToken) {
        return;
      }
      document.body.classList.remove('printing-report-a4');
      document.body.removeAttribute(PRINT_JOB_ATTR);
      clearDynamicPrintPageRule(jobToken);
      if (activeJobTokenRef.current === jobToken) {
        activeJobTokenRef.current = null;
      }
    };

    const handleWindowFocus = () => {
      if (cleanedUp) {
        return;
      }
      clearFallbackTimer();
      fallbackTimerRef.current = window.setTimeout(() => {
        fallbackTimerRef.current = null;
        const isPrintMediaActive =
          typeof window.matchMedia === 'function' && window.matchMedia('print').matches;
        if (!isPrintMediaActive) {
          cleanup();
        }
      }, FOCUS_FALLBACK_DELAY_MS);
    };

    activeDetachRef.current = detach;
    window.addEventListener('afterprint', cleanup);
    window.addEventListener('focus', handleWindowFocus);
    try {
      window.print();
    } catch (err) {
      console.error('[MonthlyReportPage] window.print failed:', err);
      cleanup();
    }
  };

  const handleSendDailyTelegram = async () => {
    setTelegramSending(true);
    setTelegramMessage(null);
    try {
      await reportsApi.sendDailyTelegram();
      setTelegramMessage('Reporte diario enviado correctamente a Telegram.');
    } catch (err) {
      console.error('[MonthlyReportPage] Failed to send daily Telegram:', err);
      setTelegramMessage(
        err instanceof ApiError
          ? err.message
          : 'No se pudo enviar el reporte diario por Telegram.',
      );
    } finally {
      setTelegramSending(false);
    }
  };

  const yearOptions = Array.from({ length: 6 }, (_, idx) => now.getFullYear() - 2 + idx);

  return (
    <div className="monthly-report-printable space-y-4">
      {/* Screen controls (hidden when printing) */}
      <div className="no-print flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-ink">Reporte Mensual</h1>
          <p className="text-xs text-ink-muted">
            Agregados deterministas en SQL: caja por fecha de pago y operación por fecha de pedido.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="report-month" className="sr-only">
            Mes
          </label>
          <select
            id="report-month"
            value={month}
            onChange={(e) => setMonth(Number(e.target.value))}
            className="h-10 rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
          >
            {MONTH_NAMES.map((label, idx) => (
              <option key={label} value={idx + 1}>
                {label}
              </option>
            ))}
          </select>

          <label htmlFor="report-year" className="sr-only">
            Año
          </label>
          <select
            id="report-year"
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="h-10 rounded-lg border border-border bg-surface px-2.5 text-sm tabular-nums text-ink lg:h-9"
          >
            {yearOptions.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>

          <Button
            size="sm"
            variant="secondary"
            loading={loading}
            onClick={() => void loadReport()}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Actualizar
          </Button>

          {user?.role === 'OWNER' && (
            <Button
              size="sm"
              variant="secondary"
              loading={telegramSending}
              onClick={() => void handleSendDailyTelegram()}
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              Enviar diario Telegram
            </Button>
          )}

          <Button
            size="sm"
            variant="primary"
            disabled={!report}
            onClick={handlePrintA4}
          >
            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
            Imprimir / Guardar PDF
          </Button>
        </div>
      </div>

      {telegramMessage && (
        <div
          role="status"
          className="no-print rounded-lg border border-border bg-surface px-3 py-2 text-xs text-ink"
        >
          {telegramMessage}
        </div>
      )}

      {loading && !report ? (
        <LoadingState label="Calculando reporte mensual..." />
      ) : error && !report ? (
        <ErrorRetryState
          title="No se pudo generar el reporte mensual"
          message={error}
          onRetry={() => void loadReport()}
        />
      ) : !report ? (
        <EmptyState
          title="Sin información en el periodo"
          description="Selecciona otro mes o año para consultar el consolidado."
        />
      ) : (
        <div className="space-y-4">
          {/* Print Header */}
          <div className="rounded-lg border border-border bg-surface p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-ink">
                  gonrod — Reporte Mensual ({MONTH_NAMES[report.period.month - 1]}{' '}
                  {report.period.year})
                </h2>
                <p className="text-xs tabular-nums text-ink-muted">
                  Periodo: {report.period.start_date} al {report.period.end_date}
                </p>
              </div>
              <Badge tone="primary">Formato A4</Badge>
            </div>
          </div>

          {/* 1. Financial Summary (payments.business_date) */}
          <div className="monthly-report-section">
            <Card
              title="Resumen financiero (criterio de caja por fecha de pago)"
              description="Ingresos cobrados activos excluyendo consumo interno y pagos anulados."
            >
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-border bg-surface-muted/40 p-3">
                  <p className="text-xs text-ink-muted">Ventas brutas</p>
                  <p className="mt-1 text-base font-bold tabular-nums text-ink">
                    S/ {report.financials.gross_sales_before_discounts}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-muted/40 p-3">
                  <p className="text-xs text-ink-muted">Descuentos otorgados</p>
                  <p className="mt-1 text-base font-bold tabular-nums text-warning">
                    - S/ {report.financials.discounts_granted_total}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-muted/40 p-3">
                  <p className="text-xs text-ink-muted">Ventas netas cobradas</p>
                  <p className="mt-1 text-base font-bold tabular-nums text-success">
                    S/ {report.financials.net_sales_collected}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-surface-muted/40 p-3">
                  <p className="text-xs text-ink-muted">Flujo neto (Ventas - Egresos)</p>
                  <p className="mt-1 text-base font-bold tabular-nums text-primary-ink">
                    S/ {report.financials.net_cashflow}
                  </p>
                </div>
              </div>

              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Cobros por método
                  </h3>
                  <dl className="space-y-1 text-xs">
                    {Object.entries(report.financials.sales_by_method).map(([method, val]) => (
                      <div key={method} className="flex justify-between">
                        <dt className="text-ink-muted">
                          {PAYMENT_METHOD_LABELS[method] ?? method}
                        </dt>
                        <dd className="font-medium tabular-nums text-ink">S/ {val}</dd>
                      </div>
                    ))}
                    <div className="flex justify-between border-t border-border pt-1">
                      <dt className="text-ink-muted">Vueltos entregados por Yape</dt>
                      <dd className="font-medium tabular-nums text-yape">
                        S/ {report.financials.yape_change_total}
                      </dd>
                    </div>
                  </dl>
                </div>

                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Egresos por categoría (Total: S/ {report.financials.expenses_total})
                  </h3>
                  <dl className="space-y-1 text-xs">
                    {Object.keys(report.financials.expenses_by_category).length === 0 ? (
                      <p className="italic text-ink-muted">Sin egresos en el mes.</p>
                    ) : (
                      Object.entries(report.financials.expenses_by_category).map(([cat, val]) => (
                        <div key={cat} className="flex justify-between">
                          <dt className="text-ink-muted">
                            {EXPENSE_CATEGORY_LABELS[cat] ?? cat}
                          </dt>
                          <dd className="font-medium tabular-nums text-danger">S/ {val}</dd>
                        </div>
                      ))
                    )}
                  </dl>
                </div>
              </div>
            </Card>
          </div>

          {/* 2. Operational Summary (orders.business_date) */}
          <div className="monthly-report-section grid gap-4 lg:grid-cols-2">
            <Card
              title="Resumen operativo (por fecha de pedido)"
              description={`Total pedidos: ${report.operations.total_orders} · Mitad y Mitad: ${report.operations.half_and_half_count} · Consumo propio: ${report.operations.internal_consumption_count} · Cancelados: ${report.operations.cancelled_orders_count}`}
            >
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Pedidos por canal
                  </h3>
                  <dl className="space-y-1 text-xs">
                    {Object.entries(report.operations.orders_by_type).map(([type, count]) => (
                      <div key={type} className="flex justify-between">
                        <dt className="text-ink-muted">{ORDER_TYPE_LABELS[type] ?? type}</dt>
                        <dd className="font-medium tabular-nums text-ink">{count}</dd>
                      </div>
                    ))}
                  </dl>

                  <h3 className="mt-3 mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Pizzas por tamaño
                  </h3>
                  <dl className="space-y-1 text-xs">
                    {Object.entries(report.operations.pizzas_by_size).map(([size, count]) => (
                      <div key={size} className="flex justify-between">
                        <dt className="text-ink-muted">{SIZE_LABELS[size] ?? size}</dt>
                        <dd className="font-medium tabular-nums text-ink">{count}</dd>
                      </div>
                    ))}
                  </dl>
                </div>

                <div>
                  <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">
                    Top variedades
                  </h3>
                  {report.operations.top_varieties.length === 0 ? (
                    <p className="text-xs italic text-ink-muted">Sin ventas de pizzas.</p>
                  ) : (
                    <ol className="space-y-1 text-xs">
                      {report.operations.top_varieties.map((item) => (
                        <li key={item.name} className="flex justify-between">
                          <span className="truncate text-ink">{item.name}</span>
                          <span className="font-semibold tabular-nums text-ink">
                            {item.quantity}
                          </span>
                        </li>
                      ))}
                    </ol>
                  )}

                  <div className="mt-3 rounded-lg border border-border bg-surface-muted/40 p-2.5 text-xs">
                    <p className="font-semibold text-ink">Pool revendible (recuperación)</p>
                    <p className="mt-0.5 tabular-nums text-ink-muted">
                      Revendidas:{' '}
                      <strong className="text-success">
                        {report.operations.resellable_recovered_vs_discarded.recovered_sold_count}
                      </strong>{' '}
                      · Descartadas:{' '}
                      <strong className="text-danger">
                        {report.operations.resellable_recovered_vs_discarded.discarded_count}
                      </strong>
                    </p>
                    <p className="tabular-nums text-ink-muted">
                      Recuperado: S/{' '}
                      {report.operations.resellable_recovered_vs_discarded.recovered_amount} (
                      {report.operations.resellable_recovered_vs_discarded.recovery_rate_pct}%)
                    </p>
                  </div>
                </div>
              </div>
            </Card>

            {/* 3. Real hours & Informative waste */}
            <div className="space-y-4">
              <Card
                title="Métricas de horario real"
                description="Excluye cierres automáticos (AUTO_TIMEOUT) y sesiones en Modo Pausa."
              >
                <dl className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded-lg border border-border bg-surface-muted/40 p-2.5">
                    <dt className="text-ink-muted">Apertura promedio</dt>
                    <dd className="mt-0.5 text-sm font-bold tabular-nums text-ink">
                      {report.real_hours_metrics.avg_open_time_local ?? '—'}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-border bg-surface-muted/40 p-2.5">
                    <dt className="text-ink-muted">Cierre promedio</dt>
                    <dd className="mt-0.5 text-sm font-bold tabular-nums text-ink">
                      {report.real_hours_metrics.avg_close_time_local ?? '—'}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-border bg-surface-muted/40 p-2.5">
                    <dt className="text-ink-muted">Duración promedio</dt>
                    <dd className="mt-0.5 text-sm font-bold tabular-nums text-ink">
                      {report.real_hours_metrics.avg_duration_minutes !== null
                        ? `${Math.round(report.real_hours_metrics.avg_duration_minutes)} min`
                        : '—'}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-border bg-surface-muted/40 p-2.5">
                    <dt className="text-ink-muted">Sesiones válidas</dt>
                    <dd className="mt-0.5 text-sm font-bold tabular-nums text-ink">
                      {report.real_hours_metrics.manual_sessions_count}
                    </dd>
                  </div>
                </dl>
                <p className="mt-2 text-xs tabular-nums text-ink-muted">
                  Excluidas: {report.real_hours_metrics.excluded_auto_timeout_count} por
                  AUTO_TIMEOUT · {report.real_hours_metrics.excluded_paused_sessions_count} por
                  pausa.
                </p>
              </Card>

              <Card
                title="Mermas informativas del mes"
                description="No descuentan dinero de caja; solo referencia de control operativo."
              >
                <div className="flex items-center justify-between text-sm">
                  <span className="text-ink-muted">Total registros:</span>
                  <span className="font-semibold tabular-nums text-ink">
                    {report.waste_informative_total.count}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-sm">
                  <span className="text-ink-muted">Costo estimado referencial:</span>
                  <span className="font-semibold tabular-nums text-ink">
                    S/ {report.waste_informative_total.estimated_cost_total}
                  </span>
                </div>
              </Card>
            </div>
          </div>

          {/* 4. Daily Breakdown Table */}
          <Card title="Desglose diario">
            {report.daily_breakdown.length === 0 ? (
              <EmptyState
                title="Sin jornadas registradas"
                description="No hay actividad diaria en el mes seleccionado."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="monthly-report-table w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-ink-muted">
                      <th className="py-2 pr-3 font-semibold">Fecha</th>
                      <th className="py-2 px-3 text-right font-semibold">Pedidos</th>
                      <th className="py-2 px-3 text-right font-semibold">Ventas netas</th>
                      <th className="py-2 px-3 text-right font-semibold">Egresos</th>
                      <th className="py-2 pl-3 text-right font-semibold">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {report.daily_breakdown.map((row) => (
                      <tr key={row.business_date}>
                        <td className="py-2 pr-3 font-medium tabular-nums text-ink">
                          {row.business_date}
                        </td>
                        <td className="py-2 px-3 text-right tabular-nums text-ink">
                          {row.orders_count}
                        </td>
                        <td className="py-2 px-3 text-right tabular-nums text-success">
                          S/ {row.net_sales_collected}
                        </td>
                        <td className="py-2 px-3 text-right tabular-nums text-danger">
                          S/ {row.expenses_total}
                        </td>
                        <td className="py-2 pl-3 text-right">
                          {row.was_paused ? (
                            <Badge tone="warning">Pausado</Badge>
                          ) : (
                            <Badge tone="neutral">Normal</Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
