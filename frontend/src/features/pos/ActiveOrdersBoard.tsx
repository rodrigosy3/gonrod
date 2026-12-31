import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Banknote,
  CheckCircle2,
  ChefHat,
  Eye,
  Printer,
  RefreshCw,
  Search,
  Truck,
  XCircle,
} from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { ordersApi } from '../../api/ordersApi';
import type {
  OrderDetailResponse,
  OrderSummaryResponse,
  PaymentMethod,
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
import { ThermalPrintRenderer } from '../../printing/ThermalPrintRenderer';
import { useThermalPrint } from '../../printing/useThermalPrint';
import { useRealtimeEvents } from '../../realtime/useRealtimeEvents';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from '../store-status/StoreStatusContext';
import { OrderCancelDispositionModal } from './OrderCancelDispositionModal';
import {
  formatMoney,
  formatOrderNumber,
  OPERATIONAL_STATUS_LABELS,
  ORDER_TYPE_UI_LABELS,
  PAYMENT_METHOD_LABELS,
  PAYMENT_STATUS_LABELS,
} from './posTypes';

type BoardFilter = 'ALL' | 'PREPARING' | 'READY' | 'UNPAID' | 'UNPRINTED';

export function ActiveOrdersBoard() {
  const { hasRole } = useAuth();
  const { storeStatus } = useStoreStatus();
  const canOperateCash = hasRole(['OWNER', 'ADMIN', 'CASHIER']);

  const [orders, setOrders] = useState<OrderSummaryResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ticketQuery, setTicketQuery] = useState('');
  const [activeFilter, setActiveFilter] = useState<BoardFilter>('ALL');
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Cancel modal target
  const [cancelTarget, setCancelTarget] = useState<OrderSummaryResponse | null>(null);

  // Collect payment modal state
  const [payTarget, setPayTarget] = useState<OrderSummaryResponse | null>(null);
  const [payMethod, setPayMethod] = useState<PaymentMethod>('CASH');
  const [payAmount, setPayAmount] = useState('');
  const [payCashReceived, setPayCashReceived] = useState('');
  const [payYapeChange, setPayYapeChange] = useState('');
  const [paySubmitting, setPaySubmitting] = useState(false);
  const [payError, setPayError] = useState<string | null>(null);

  const {
    activeJob,
    previewOpen,
    printKitchen,
    printCustomer,
    triggerWindowPrint,
    closePreview,
  } = useThermalPrint();

  const fetchOrders = useCallback(async () => {
    setError(null);
    try {
      const data = await ordersApi.listOrders(
        storeStatus?.business_date
          ? { business_date: storeStatus.business_date }
          : undefined,
      );
      setOrders(data);
    } catch (err) {
      console.error('[ActiveOrdersBoard] Failed to load orders:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar el tablero de pedidos.',
      );
    } finally {
      setLoading(false);
    }
  }, [storeStatus?.business_date]);

  useEffect(() => {
    setLoading(true);
    void fetchOrders();
  }, [fetchOrders]);

  // Live refresh on WebSocket events
  useRealtimeEvents(
    ['order.created', 'order.updated', 'resellable.updated', 'cash.updated'],
    () => {
      void fetchOrders();
    },
  );

  const filteredOrders = useMemo(() => {
    const cleanedTicket = ticketQuery.replace(/[^\d]/g, '');
    const parsedTicket = cleanedTicket ? Number(cleanedTicket) : null;

    return orders.filter((order) => {
      if (parsedTicket !== null && order.order_number !== parsedTicket) {
        return false;
      }
      switch (activeFilter) {
        case 'PREPARING':
          return order.operational_status === 'PREPARING';
        case 'READY':
          return order.operational_status === 'READY';
        case 'UNPAID':
          return (
            order.operational_status !== 'CANCELLED' &&
            order.payment_status !== 'PAID'
          );
        case 'UNPRINTED':
          return !order.is_printed && order.operational_status !== 'CANCELLED';
        default:
          return true;
      }
    });
  }, [orders, ticketQuery, activeFilter]);

  const counts = useMemo(
    () => ({
      all: orders.length,
      preparing: orders.filter((o) => o.operational_status === 'PREPARING').length,
      ready: orders.filter((o) => o.operational_status === 'READY').length,
      unpaid: orders.filter(
        (o) => o.operational_status !== 'CANCELLED' && o.payment_status !== 'PAID',
      ).length,
      unprinted: orders.filter(
        (o) => !o.is_printed && o.operational_status !== 'CANCELLED',
      ).length,
    }),
    [orders],
  );

  const handleTransition = async (orderId: string, status: 'READY' | 'DELIVERED') => {
    setBusyOrderId(orderId);
    setActionError(null);
    try {
      const updated = await ordersApi.updateOperationalStatus(orderId, {
        operational_status: status,
      });
      setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
    } catch (err) {
      console.error('[ActiveOrdersBoard] Status update failed:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo actualizar el estado del pedido.',
      );
    } finally {
      setBusyOrderId(null);
    }
  };

  const handleMarkPrinted = async (orderId: string) => {
    setBusyOrderId(orderId);
    setActionError(null);
    try {
      const updated = await ordersApi.markPrinted(orderId);
      setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
    } catch (err) {
      console.error('[ActiveOrdersBoard] Mark printed failed:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo marcar el pedido como impreso.',
      );
    } finally {
      setBusyOrderId(null);
    }
  };

  const handleLoadAndPrint = async (
    orderId: string,
    kind: 'kitchen' | 'customer',
    previewOnly = false,
  ) => {
    setBusyOrderId(orderId);
    setActionError(null);
    try {
      const detail: OrderDetailResponse = await ordersApi.getOrder(orderId);
      if (kind === 'kitchen') {
        printKitchen(detail, { previewOnly });
      } else {
        printCustomer(detail, { previewOnly });
      }
    } catch (err) {
      console.error('[ActiveOrdersBoard] Failed to fetch ticket detail:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo obtener el ticket del pedido.',
      );
    } finally {
      setBusyOrderId(null);
    }
  };

  const openPaymentModal = (order: OrderSummaryResponse) => {
    setPayTarget(order);
    setPayMethod('CASH');
    setPayAmount(order.balance_due);
    setPayCashReceived('');
    setPayYapeChange('');
    setPayError(null);
  };

  const handleConfirmPayment = async () => {
    if (!payTarget) return;
    setPayError(null);

    const amountNum = Number(payAmount);
    if (Number.isNaN(amountNum) || amountNum <= 0) {
      setPayError('Ingresa un monto mayor a S/ 0.00.');
      return;
    }

    const cashRecNum = payCashReceived.trim() === '' ? null : Number(payCashReceived);
    const yapeChNum = payYapeChange.trim() === '' ? 0 : Number(payYapeChange);

    if (payMethod === 'CASH') {
      if (yapeChNum > 0 && cashRecNum === null) {
        setPayError('Ingresa el efectivo recibido para calcular el vuelto por Yape.');
        return;
      }
      if (cashRecNum !== null && cashRecNum - amountNum - yapeChNum < -0.001) {
        setPayError('El efectivo recibido debe cubrir el monto y el vuelto por Yape.');
        return;
      }
    }

    setPaySubmitting(true);
    try {
      const updated = await ordersApi.addPayment(payTarget.id, {
        payment_method: payMethod,
        amount: formatMoney(amountNum),
        cash_received: payMethod === 'CASH' && cashRecNum !== null ? formatMoney(cashRecNum) : null,
        change_via_yape: payMethod === 'CASH' ? formatMoney(yapeChNum) : '0.00',
      });
      setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
      setPayTarget(null);
    } catch (err) {
      console.error('[ActiveOrdersBoard] Failed to register order payment:', err);
      setPayError(
        err instanceof ApiError ? err.message : 'No se pudo registrar el pago.',
      );
    } finally {
      setPaySubmitting(false);
    }
  };

  const payAmountNum = Number(payAmount) || 0;
  const payCashRecNum = payCashReceived.trim() === '' ? null : Number(payCashReceived);
  const payYapeChNum = payYapeChange.trim() === '' ? 0 : Number(payYapeChange);
  const payTotalChange =
    payMethod === 'CASH' && payCashRecNum !== null && payCashRecNum > payAmountNum
      ? payCashRecNum - payAmountNum
      : 0;
  const payPhysicalChange =
    payCashRecNum !== null ? payCashRecNum - payAmountNum - payYapeChNum : 0;

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-ink">Tablero #Ticket</h1>
          <p className="text-xs text-ink-muted">
            Seguimiento en vivo por número de ticket, estados de cocina, cobros y reimpresión 58 mm.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => void fetchOrders()}>
          <RefreshCw className="h-4 w-4" aria-hidden="true" />
          Actualizar
        </Button>
      </div>

      {/* Numeric #ticket search + quick filters */}
      <Card className="flex flex-col gap-3 p-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-xs">
          <label htmlFor="ticket-search-input" className="sr-only">
            Buscar por número de ticket
          </label>
          <Search
            className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-ink-muted lg:top-2.5"
            aria-hidden="true"
          />
          <input
            id="ticket-search-input"
            type="search"
            inputMode="numeric"
            value={ticketQuery}
            onChange={(e) => setTicketQuery(e.target.value)}
            placeholder="Buscar #ticket (ej. 01, 14)"
            className="min-h-[44px] w-full rounded-lg border border-border bg-surface pl-9 pr-3 font-mono text-sm tabular-nums text-ink focus:border-primary focus:outline-none lg:min-h-[38px]"
          />
        </div>

        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filtros rápidos">
          {(
            [
              { id: 'ALL', label: `Todos (${counts.all})` },
              { id: 'PREPARING', label: `En cocina (${counts.preparing})` },
              { id: 'READY', label: `Listos (${counts.ready})` },
              { id: 'UNPAID', label: `Pendientes de pago (${counts.unpaid})` },
              { id: 'UNPRINTED', label: `Sin imprimir (${counts.unprinted})` },
            ] as const
          ).map((f) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={activeFilter === f.id}
              onClick={() => setActiveFilter(f.id)}
              className={`min-h-[38px] rounded-lg border px-2.5 text-xs font-medium tabular-nums transition-colors lg:min-h-[34px] ${
                activeFilter === f.id
                  ? 'border-primary bg-primary text-white'
                  : 'border-border bg-surface text-ink-muted hover:bg-surface-muted hover:text-ink'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </Card>

      {actionError && (
        <div
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {actionError}
        </div>
      )}

      {/* 4 Mandatory States */}
      {loading ? (
        <LoadingState label="Cargando pedidos de la jornada..." />
      ) : error ? (
        <ErrorRetryState
          title="No se pudo cargar el tablero de pedidos"
          message={error}
          onRetry={() => void fetchOrders()}
        />
      ) : filteredOrders.length === 0 ? (
        <EmptyState
          title="Sin pedidos que coincidan"
          description={
            ticketQuery || activeFilter !== 'ALL'
              ? 'Prueba limpiando la búsqueda por #ticket o cambiando el filtro activo.'
              : 'Los pedidos registrados desde el POS aparecerán aquí automáticamente en tiempo real.'
          }
          action={
            ticketQuery || activeFilter !== 'ALL' ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setTicketQuery('');
                  setActiveFilter('ALL');
                }}
              >
                Limpiar filtros
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {filteredOrders.map((order) => {
            const isBusy = busyOrderId === order.id;
            const isCancelled = order.operational_status === 'CANCELLED';
            const canCollectBalance =
              canOperateCash &&
              !isCancelled &&
              order.order_type !== 'INTERNAL_CONSUMPTION' &&
              order.payment_status !== 'PAID';

            const opTone =
              order.operational_status === 'READY'
                ? 'success'
                : order.operational_status === 'PREPARING'
                  ? 'warning'
                  : order.operational_status === 'CANCELLED'
                    ? 'danger'
                    : 'neutral';

            const payTone =
              order.payment_status === 'PAID'
                ? 'success'
                : order.payment_status === 'PARTIAL'
                  ? 'warning'
                  : 'danger';

            return (
              <Card
                key={order.id}
                className={`flex flex-col justify-between gap-3 p-3.5 ${
                  isCancelled ? 'opacity-70' : ''
                }`}
              >
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-lg font-extrabold tabular-nums text-ink">
                        {formatOrderNumber(order.order_number)}
                      </span>
                      <Badge tone="neutral">{ORDER_TYPE_UI_LABELS[order.order_type]}</Badge>
                      <Badge tone={opTone}>
                        {OPERATIONAL_STATUS_LABELS[order.operational_status]}
                      </Badge>
                      <Badge tone={payTone}>{PAYMENT_STATUS_LABELS[order.payment_status]}</Badge>
                      {!order.is_printed && !isCancelled && (
                        <Badge tone="warning">Sin imprimir</Badge>
                      )}
                    </div>

                    <div className="text-right">
                      <p className="text-sm font-bold tabular-nums text-ink">
                        S/ {order.total_amount}
                      </p>
                      {Number(order.balance_due) > 0 && !isCancelled && (
                        <p className="text-[11px] font-semibold tabular-nums text-danger">
                          Saldo: S/ {order.balance_due}
                        </p>
                      )}
                    </div>
                  </div>

                  {order.customer_name && (
                    <p className="text-xs font-medium text-ink">
                      Cliente: {order.customer_name}
                    </p>
                  )}

                  <ul className="space-y-0.5 text-xs text-ink-muted">
                    {order.items.map((item) => (
                      <li key={item.id}>
                        <span className="font-semibold text-ink">{item.quantity}x</span>{' '}
                        {item.item_name_snapshot}
                        {item.extra_cheese_qty > 0 && ` (+Queso x${item.extra_cheese_qty})`}
                      </li>
                    ))}
                  </ul>

                  {order.includes_garlic_bread && (
                    <p className="text-[11px] font-semibold text-primary-ink">
                      * Incluye pan al ajo de cortesía
                    </p>
                  )}
                  {order.customer_note && (
                    <p className="text-[11px] text-ink-muted">Nota: {order.customer_note}</p>
                  )}
                </div>

                {/* Action bar */}
                <div className="flex flex-wrap items-center gap-1.5 border-t border-border pt-2.5">
                  {order.operational_status === 'PREPARING' && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => void handleTransition(order.id, 'READY')}
                    >
                      <ChefHat className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                      Marcar Listo
                    </Button>
                  )}

                  {(order.operational_status === 'PREPARING' ||
                    order.operational_status === 'READY') && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => void handleTransition(order.id, 'DELIVERED')}
                    >
                      <Truck className="h-3.5 w-3.5" aria-hidden="true" />
                      Entregado
                    </Button>
                  )}

                  {canCollectBalance && (
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => openPaymentModal(order)}
                    >
                      <Banknote className="h-3.5 w-3.5" aria-hidden="true" />
                      Cobrar saldo
                    </Button>
                  )}

                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => void handleLoadAndPrint(order.id, 'kitchen', false)}
                  >
                    <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                    Imprimir Comanda
                  </Button>

                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => void handleLoadAndPrint(order.id, 'customer', false)}
                  >
                    <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                    Imprimir Nota Cliente
                  </Button>

                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    aria-label={`Vista previa nota cliente ${formatOrderNumber(order.order_number)}`}
                    onClick={() => void handleLoadAndPrint(order.id, 'customer', true)}
                  >
                    <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                    Vista previa
                  </Button>

                  {!order.is_printed && !isCancelled && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => void handleMarkPrinted(order.id)}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                      Marcar impreso
                    </Button>
                  )}

                  {canOperateCash && !isCancelled && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={isBusy}
                      onClick={() => setCancelTarget(order)}
                      className="ml-auto text-danger hover:bg-danger-soft hover:text-danger"
                    >
                      <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      Anular
                    </Button>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Cancel modal with unitary physical pizza breakdown */}
      <OrderCancelDispositionModal
        open={Boolean(cancelTarget)}
        order={cancelTarget}
        onClose={() => setCancelTarget(null)}
        onCancelled={(updated) => {
          setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
        }}
      />

      {/* Collect deferred/partial payment modal */}
      <Modal
        open={Boolean(payTarget)}
        title={
          payTarget
            ? `Cobrar saldo — Pedido ${formatOrderNumber(payTarget.order_number)}`
            : 'Cobrar saldo'
        }
        description={
          payTarget
            ? `Saldo pendiente: S/ ${payTarget.balance_due} (Total: S/ ${payTarget.total_amount})`
            : undefined
        }
        onClose={() => {
          if (!paySubmitting) setPayTarget(null);
        }}
        footer={
          <>
            <Button
              variant="secondary"
              size="sm"
              disabled={paySubmitting}
              onClick={() => setPayTarget(null)}
            >
              Cancelar
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={paySubmitting}
              onClick={() => void handleConfirmPayment()}
            >
              Registrar pago
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          {payError && (
            <div
              role="alert"
              className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              {payError}
            </div>
          )}

          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label htmlFor="board-pay-method" className="mb-1 block text-xs font-medium text-ink">
                Método de pago
              </label>
              <select
                id="board-pay-method"
                value={payMethod}
                onChange={(e) => {
                  const next = e.target.value as PaymentMethod;
                  setPayMethod(next);
                  if (next !== 'CASH') {
                    setPayCashReceived('');
                    setPayYapeChange('');
                  }
                }}
                className="min-h-[40px] w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink"
              >
                {(['CASH', 'YAPE', 'BANK_TRANSFER', 'CARD'] as PaymentMethod[]).map((m) => (
                  <option key={m} value={m}>
                    {PAYMENT_METHOD_LABELS[m]}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="board-pay-amount" className="mb-1 block text-xs font-medium text-ink">
                Monto (S/)
              </label>
              <input
                id="board-pay-amount"
                type="number"
                inputMode="decimal"
                min="0.10"
                step="0.50"
                value={payAmount}
                onChange={(e) => setPayAmount(e.target.value)}
                className="min-h-[40px] w-full rounded-lg border border-border bg-surface px-2.5 text-sm tabular-nums text-ink"
              />
            </div>
          </div>

          {payMethod === 'CASH' && (
            <div className="space-y-2 rounded-lg border border-border bg-surface-muted/40 p-3">
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label
                    htmlFor="board-cash-received"
                    className="mb-1 block text-xs font-medium text-ink"
                  >
                    Efectivo recibido (S/)
                  </label>
                  <input
                    id="board-cash-received"
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step="0.50"
                    value={payCashReceived}
                    onChange={(e) => setPayCashReceived(e.target.value)}
                    placeholder="Opcional"
                    className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs tabular-nums text-ink"
                  />
                </div>
                {payTotalChange > 0 && (
                  <div>
                    <label
                      htmlFor="board-yape-change"
                      className="mb-1 block text-xs font-medium text-yape"
                    >
                      De los cuales por Yape (S/)
                    </label>
                    <input
                      id="board-yape-change"
                      type="number"
                      inputMode="decimal"
                      min="0"
                      step="0.50"
                      value={payYapeChange}
                      onChange={(e) => setPayYapeChange(e.target.value)}
                      placeholder="0.00"
                      className="min-h-[38px] w-full rounded-lg border border-yape/40 bg-surface px-2.5 text-xs tabular-nums text-ink"
                    />
                  </div>
                )}
              </div>

              {payTotalChange > 0 && (
                <div className="space-y-0.5 text-xs">
                  <div className="flex justify-between">
                    <span className="text-ink-muted">Vuelto total:</span>
                    <strong className="tabular-nums">S/ {formatMoney(payTotalChange)}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-ink-muted">Vuelto físico a entregar:</span>
                    <strong
                      className={`tabular-nums ${
                        payPhysicalChange < -0.001 ? 'text-danger' : 'text-success'
                      }`}
                    >
                      S/ {formatMoney(Math.max(0, payPhysicalChange))}
                    </strong>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </Modal>

      {/* Thermal 58 mm print portal & preview modal */}
      <ThermalPrintRenderer
        activeJob={activeJob}
        previewOpen={previewOpen}
        onPrintNow={triggerWindowPrint}
        onClosePreview={closePreview}
        onMarkPrinted={(orderId) => void handleMarkPrinted(orderId)}
        markingPrinted={Boolean(activeJob && busyOrderId === activeJob.order.id)}
      />
    </div>
  );
}
