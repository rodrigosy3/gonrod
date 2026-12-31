import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Banknote, RefreshCw, Smartphone, Wallet } from 'lucide-react';
import { cashApi } from '../../api/cashApi';
import { ApiError } from '../../api/httpClient';
import { ordersApi } from '../../api/ordersApi';
import type {
  DailyCashSummaryResponse,
  ExpenseCreateRequest,
  ExpenseResponse,
  PaymentMethod,
  UnpaidOrderSummaryItem,
} from '../../api/types';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
  Modal,
} from '../../components/ui';
import { useRealtimeEvents } from '../../realtime/useRealtimeEvents';
import { useStoreStatus } from '../store-status/StoreStatusContext';
import { ExpenseQuickForm } from './ExpenseQuickForm';
import { PendingYapeList } from './PendingYapeList';

const ORDER_TYPE_LABELS: Record<UnpaidOrderSummaryItem['order_type'], string> = {
  DINE_IN: 'Mesa',
  TAKEOUT: 'Para llevar',
  PICKUP: 'Recojo',
  INTERNAL_CONSUMPTION: 'Consumo interno',
};

export function DailyCashPage() {
  const { storeStatus } = useStoreStatus();
  const [businessDate, setBusinessDate] = useState<string>('');
  const [summary, setSummary] = useState<DailyCashSummaryResponse | null>(null);
  const [expenses, setExpenses] = useState<ExpenseResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyPaymentId, setBusyPaymentId] = useState<string | null>(null);

  // Payment collection modal for unpaid/partial orders
  const [payingOrder, setPayingOrder] = useState<UnpaidOrderSummaryItem | null>(null);
  const [payMethod, setPayMethod] = useState<PaymentMethod>('CASH');
  const [payAmount, setPayAmount] = useState('');
  const [cashReceived, setCashReceived] = useState('');
  const [changeViaYape, setChangeViaYape] = useState('0.00');
  const [paySubmitting, setPaySubmitting] = useState(false);
  const [payError, setPayError] = useState<string | null>(null);

  const effectiveDate = businessDate || storeStatus?.business_date || undefined;

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, expensesRes] = await Promise.all([
        cashApi.getDailySummary(effectiveDate),
        cashApi.listExpenses(effectiveDate),
      ]);
      setSummary(summaryRes);
      setExpenses(expensesRes);
    } catch (err) {
      console.error('[DailyCashPage] Failed to load cash summary:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar el cuadre diario.',
      );
    } finally {
      setLoading(false);
    }
  }, [effectiveDate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Live refresh on WebSocket cash/order updates
  useRealtimeEvents(['cash.updated', 'order.updated', 'order.created'], () => {
    void loadData();
  });

  const handleVerifyOrReclassifyYape = async (paymentId: string) => {
    setActionError(null);
    setBusyPaymentId(paymentId);
    try {
      await cashApi.verifyOrReclassifyYape(paymentId);
      await loadData();
    } catch (err) {
      console.error('[DailyCashPage] Failed to verify/reclassify Yape:', err);
      setActionError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo actualizar el pago Yape.',
      );
    } finally {
      setBusyPaymentId(null);
    }
  };

  const handleCreateExpense = async (payload: ExpenseCreateRequest) => {
    setActionError(null);
    await cashApi.registerExpense(payload);
    await loadData();
  };

  const openPayModal = (order: UnpaidOrderSummaryItem) => {
    setPayingOrder(order);
    setPayMethod('CASH');
    setPayAmount(order.balance_due);
    setCashReceived('');
    setChangeViaYape('0.00');
    setPayError(null);
  };

  const handleCollectPayment = async (event: FormEvent) => {
    event.preventDefault();
    if (!payingOrder) {
      return;
    }
    const parsedAmount = Number(payAmount);
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setPayError('Ingresa un monto válido mayor a 0.');
      return;
    }

    const parsedChangeYape = payMethod === 'CASH' ? Number(changeViaYape || '0') : 0;
    const parsedCashReceived =
      payMethod === 'CASH' && cashReceived.trim() !== '' ? Number(cashReceived) : null;

    if (parsedChangeYape > 0 && (parsedCashReceived === null || !Number.isFinite(parsedCashReceived))) {
      setPayError('Para dar vuelto por Yape, indica el efectivo recibido.');
      return;
    }

    setPaySubmitting(true);
    setPayError(null);
    try {
      await ordersApi.addPayment(payingOrder.order_id, {
        payment_method: payMethod,
        amount: parsedAmount.toFixed(2),
        cash_received: parsedCashReceived !== null ? parsedCashReceived.toFixed(2) : null,
        change_via_yape: parsedChangeYape > 0 ? parsedChangeYape.toFixed(2) : '0.00',
      });
      setPayingOrder(null);
      await loadData();
    } catch (err) {
      console.error('[DailyCashPage] Failed to add order payment:', err);
      setPayError(
        err instanceof ApiError ? err.message : 'No se pudo registrar el cobro.',
      );
    } finally {
      setPaySubmitting(false);
    }
  };

  if (loading && !summary) {
    return <LoadingState label="Cargando cuadre diario..." />;
  }

  if (error && !summary) {
    return (
      <ErrorRetryState
        title="No se pudo cargar el cuadre diario"
        message={error}
        onRetry={() => void loadData()}
      />
    );
  }

  if (!summary) {
    return (
      <EmptyState
        title="Sin datos de caja"
        description="No se encontraron movimientos para la jornada seleccionada."
      />
    );
  }

  return (
    <div className="space-y-4">
      {/* Header & date filter */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-ink">Cuadre Diario y Egresos</h1>
          <p className="text-xs text-ink-muted">
            Criterio de caja por fecha de pago · Jornada{' '}
            <span className="font-medium tabular-nums text-ink">{summary.business_date}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="cash-date-filter" className="text-xs font-medium text-ink-muted">
            Fecha operativa
          </label>
          <input
            id="cash-date-filter"
            type="date"
            value={businessDate || summary.business_date}
            onChange={(e) => setBusinessDate(e.target.value)}
            className="h-10 rounded-lg border border-border bg-surface px-2.5 text-sm tabular-nums text-ink lg:h-9"
          />
          <Button
            variant="secondary"
            size="sm"
            loading={loading}
            onClick={() => void loadData()}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Actualizar
          </Button>
        </div>
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger"
        >
          {actionError}
        </div>
      )}

      {!summary.has_session_opened && (
        <div
          role="status"
          className="rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
        >
          Aún no se ha abierto sesión de tienda en esta jornada: la caja chica base figura en{' '}
          <strong className="tabular-nums">S/ 0.00</strong> (referencial configurada:{' '}
          <strong className="tabular-nums">S/ {summary.default_opening_cash}</strong>).
        </div>
      )}

      {/* Primary KPI cards: Efectivo esperado vs Saldo neto Yape */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card
          title="Efectivo físico esperado en cajón"
          actions={
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-success-soft text-success">
              <Banknote className="h-4 w-4" aria-hidden="true" />
            </span>
          }
        >
          <p
            data-testid="expected-physical-cash"
            className="text-2xl font-bold tabular-nums text-ink"
          >
            S/ {summary.expected_physical_cash}
          </p>
          <dl className="mt-3 space-y-1.5 border-t border-border pt-3 text-xs">
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">
                Caja chica base{' '}
                <span className="italic">(no suma a ventas)</span>
              </dt>
              <dd className="font-medium tabular-nums text-ink">
                S/ {summary.opening_cash_amount}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">+ Ventas en efectivo</dt>
              <dd className="font-medium tabular-nums text-success">
                + S/ {summary.cash_sales}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">+ Vueltos dados por Yape</dt>
              <dd className="font-medium tabular-nums text-yape">
                + S/ {summary.yape_change_out}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">- Egresos en efectivo</dt>
              <dd className="font-medium tabular-nums text-danger">
                - S/ {summary.cash_expenses}
              </dd>
            </div>
          </dl>
        </Card>

        <Card
          title="Saldo neto Yape"
          actions={
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-yape-soft text-yape">
              <Smartphone className="h-4 w-4" aria-hidden="true" />
            </span>
          }
        >
          <p
            data-testid="expected-net-yape"
            className="text-2xl font-bold tabular-nums text-yape"
          >
            S/ {summary.expected_net_yape}
          </p>
          <dl className="mt-3 space-y-1.5 border-t border-border pt-3 text-xs">
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">Ventas Yape verificadas</dt>
              <dd className="font-medium tabular-nums text-success">
                S/ {summary.yape_sales_verified}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">Ventas Yape por verificar</dt>
              <dd className="font-medium tabular-nums text-warning">
                S/ {summary.yape_sales_pending}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">- Vueltos dados por Yape</dt>
              <dd className="font-medium tabular-nums text-danger">
                - S/ {summary.yape_change_out}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-ink-muted">- Egresos por Yape</dt>
              <dd className="font-medium tabular-nums text-danger">
                - S/ {summary.yape_expenses}
              </dd>
            </div>
          </dl>
        </Card>
      </div>

      {/* Compact secondary totals */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-lg border border-border bg-surface p-3">
          <p className="text-xs text-ink-muted">Ventas netas cobradas</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-ink">
            S/ {summary.total_net_sales}
          </p>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <p className="text-xs text-ink-muted">Tarjeta / Transferencia</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-ink">
            S/ {(Number(summary.card_sales) + Number(summary.bank_transfer_sales)).toFixed(2)}
          </p>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <p className="text-xs text-ink-muted">Egresos totales</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-danger">
            S/ {summary.total_expenses}
          </p>
        </div>
        <div className="rounded-lg border border-border bg-surface p-3">
          <p className="text-xs text-ink-muted">Volumen jornada</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-ink">
            {summary.volume_metrics.commercial_orders_count} pedidos ·{' '}
            {summary.volume_metrics.pizzas_sold_count} pizzas
          </p>
        </div>
      </div>

      {/* Pending Yape verification & Cash->Yape reclassification */}
      <PendingYapeList
        pendingYape={summary.pending_yape_payments}
        reclassifiableCash={summary.reclassifiable_cash_payments}
        busyPaymentId={busyPaymentId}
        onVerifyOrReclassify={handleVerifyOrReclassifyYape}
      />

      {/* Unpaid / partial orders */}
      <Card
        title="Pedidos con pago pendiente o parcial"
        description="Registra el cobro directo cuando el cliente recoge o cancela la mesa."
        actions={
          <Badge tone={summary.unpaid_orders.length > 0 ? 'warning' : 'success'}>
            {summary.unpaid_orders.length} por cobrar
          </Badge>
        }
      >
        {summary.unpaid_orders.length === 0 ? (
          <EmptyState
            title="Sin saldos pendientes"
            description="Todos los pedidos activos de la jornada están pagados."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Pedidos pendientes de pago">
            {summary.unpaid_orders.map((order) => (
              <li
                key={order.order_id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-bold text-ink">
                      #{order.order_number}
                    </span>
                    <Badge tone="neutral">{ORDER_TYPE_LABELS[order.order_type]}</Badge>
                    <Badge tone={order.payment_status === 'PARTIAL' ? 'warning' : 'danger'}>
                      {order.payment_status === 'PARTIAL' ? 'Parcial' : 'Pendiente'}
                    </Badge>
                    {order.customer_name && (
                      <span className="truncate text-xs text-ink-muted">
                        {order.customer_name}
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs tabular-nums text-ink-muted">
                    Total S/ {order.total_amount} · Pagado S/ {order.amount_paid} ·{' '}
                    <strong className="text-ink">Saldo S/ {order.balance_due}</strong>
                  </p>
                </div>

                <Button size="sm" variant="primary" onClick={() => openPayModal(order)}>
                  <Wallet className="h-3.5 w-3.5" aria-hidden="true" />
                  Registrar cobro
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {/* Quick daily expenses */}
      <ExpenseQuickForm expenses={expenses} onCreateExpense={handleCreateExpense} />

      {/* Collect payment modal */}
      <Modal
        open={payingOrder !== null}
        onClose={() => setPayingOrder(null)}
        title={
          payingOrder ? `Registrar cobro — Ticket #${payingOrder.order_number}` : 'Registrar cobro'
        }
        description={
          payingOrder
            ? `Saldo pendiente: S/ ${payingOrder.balance_due}`
            : undefined
        }
      >
        <form onSubmit={(e) => void handleCollectPayment(e)} className="space-y-3">
          <div>
            <label htmlFor="collect-method" className="mb-1 block text-xs font-medium text-ink">
              Método de pago
            </label>
            <select
              id="collect-method"
              value={payMethod}
              onChange={(e) => setPayMethod(e.target.value as PaymentMethod)}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            >
              <option value="CASH">Efectivo</option>
              <option value="YAPE">Yape</option>
              <option value="CARD">Tarjeta</option>
              <option value="BANK_TRANSFER">Transferencia</option>
            </select>
          </div>

          <div>
            <label htmlFor="collect-amount" className="mb-1 block text-xs font-medium text-ink">
              Monto a cobrar (S/)
            </label>
            <input
              id="collect-amount"
              type="number"
              step="0.01"
              min="0.01"
              value={payAmount}
              onChange={(e) => setPayAmount(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          {payMethod === 'CASH' && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label
                  htmlFor="collect-cash-received"
                  className="mb-1 block text-xs font-medium text-ink"
                >
                  Efectivo recibido (opc.)
                </label>
                <input
                  id="collect-cash-received"
                  type="number"
                  step="0.01"
                  min="0"
                  value={cashReceived}
                  onChange={(e) => setCashReceived(e.target.value)}
                  placeholder="Ej. 50.00"
                  className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
                />
              </div>
              <div>
                <label
                  htmlFor="collect-change-yape"
                  className="mb-1 block text-xs font-medium text-ink"
                >
                  Vuelto por Yape (S/)
                </label>
                <input
                  id="collect-change-yape"
                  type="number"
                  step="0.01"
                  min="0"
                  value={changeViaYape}
                  onChange={(e) => setChangeViaYape(e.target.value)}
                  className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
                />
              </div>
            </div>
          )}

          {payError && (
            <p role="alert" className="text-xs text-danger">
              {payError}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={() => setPayingOrder(null)}>
              Cancelar
            </Button>
            <Button type="submit" loading={paySubmitting}>
              Guardar cobro
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
