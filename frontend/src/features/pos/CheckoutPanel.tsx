import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Banknote,
  ChevronDown,
  ChevronUp,
  Clock,
  Minus,
  Plus,
  RefreshCw,
  Search,
  Smartphone,
  Trash2,
  UtensilsCrossed,
} from 'lucide-react';
import { lookupApi } from '../../api/lookupApi';
import type {
  LookupSource,
  OrderCreateRequest,
  OrderType,
  PaymentCreateInput,
  PaymentMethod,
} from '../../api/types';
import { Badge, Button, Card } from '../../components/ui';
import type { StoredOrderDraft } from '../../offline/indexedDbStore';
import {
  cartItemToOrderInput,
  computeCartItemLineTotal,
  computeCartSubtotal,
  formatMoney,
  isPizzaCategory,
  ORDER_TYPE_UI_LABELS,
  PAYMENT_METHOD_LABELS,
  PREP_STATE_UI_LABELS,
  type CartItem,
} from './posTypes';

interface CustomPaymentRow {
  localId: string;
  payment_method: PaymentMethod;
  amount: string;
  cash_received: string;
  change_via_yape: string;
}

export interface CheckoutPanelProps {
  items: CartItem[];
  orderType: OrderType;
  isWaiter: boolean;
  submitting: boolean;
  submitError: string | null;
  pendingDrafts: StoredOrderDraft[];
  retryingDraftId: string | null;
  onOrderTypeChange: (next: OrderType) => void;
  onUpdateItemQty: (localId: string, delta: number) => void;
  onToggleItemExtraCheese: (localId: string, enabled: boolean) => void;
  onToggleItemBox: (localId: string, includeBox: boolean) => void;
  onRemoveItem: (localId: string) => void;
  onClearCart: () => void;
  onSubmitOrder: (payload: OrderCreateRequest, summaryLabel: string, estimatedTotal: string) => void;
  onRetryDraft: (clientOperationId: string) => void;
  onDiscardDraft: (clientOperationId: string) => void;
}

function createEmptyPaymentRow(defaultAmount: string): CustomPaymentRow {
  return {
    localId: `pay-row-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    payment_method: 'CASH',
    amount: defaultAmount,
    cash_received: '',
    change_via_yape: '',
  };
}

export function CheckoutPanel({
  items,
  orderType,
  isWaiter,
  submitting,
  submitError,
  pendingDrafts,
  retryingDraftId,
  onOrderTypeChange,
  onUpdateItemQty,
  onToggleItemExtraCheese,
  onToggleItemBox,
  onRemoveItem,
  onClearCart,
  onSubmitOrder,
  onRetryDraft,
  onDiscardDraft,
}: CheckoutPanelProps) {
  const [includesGarlicBread, setIncludesGarlicBread] = useState(false);
  const [customerDni, setCustomerDni] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [customerNote, setCustomerNote] = useState('');
  const [discountAmount, setDiscountAmount] = useState('');
  const [discountReason, setDiscountReason] = useState('');

  // Non-blocking Decolecta document lookup state
  const [lookupState, setLookupState] = useState<'idle' | 'loading' | 'found' | 'manual'>('idle');
  const [lookupSource, setLookupSource] = useState<LookupSource | null>(null);
  const lastLookedUpDocRef = useRef<string>('');

  // Optional custom / split / cash-change-via-Yape payment section
  const [showCustomPayments, setShowCustomPayments] = useState(false);
  const [paymentRows, setPaymentRows] = useState<CustomPaymentRow[]>([]);
  const [localValidationError, setLocalValidationError] = useState<string | null>(null);

  const isInternal = !isWaiter && orderType === 'INTERNAL_CONSUMPTION';
  const isTakeoutOrPickup = orderType === 'TAKEOUT' || orderType === 'PICKUP';

  const subtotal = computeCartSubtotal(items, isInternal);
  const numericDiscount =
    isWaiter || isInternal ? 0 : Math.max(0, Number(discountAmount) || 0);
  const total = Math.max(0, subtotal - numericDiscount);

  const availableOrderTypes: OrderType[] = isWaiter
    ? ['DINE_IN', 'TAKEOUT', 'PICKUP']
    : ['DINE_IN', 'TAKEOUT', 'PICKUP', 'INTERNAL_CONSUMPTION'];

  // Reset form fields when cart is emptied after a successful submit
  useEffect(() => {
    if (items.length === 0) {
      setIncludesGarlicBread(false);
      setCustomerDni('');
      setCustomerName('');
      setCustomerNote('');
      setDiscountAmount('');
      setDiscountReason('');
      setLookupState('idle');
      setLookupSource(null);
      lastLookedUpDocRef.current = '';
      setShowCustomPayments(false);
      setPaymentRows([]);
      setLocalValidationError(null);
    }
  }, [items.length]);

  // Auto-lookup DNI (8 digits) or RUC (11 digits) without ever blocking input or submission
  useEffect(() => {
    const digitsOnly = customerDni.replace(/\D/g, '');
    if (digitsOnly.length !== 8 && digitsOnly.length !== 11) {
      setLookupState('idle');
      setLookupSource(null);
      lastLookedUpDocRef.current = '';
      return;
    }

    if (lastLookedUpDocRef.current === digitsOnly) {
      return;
    }
    lastLookedUpDocRef.current = digitsOnly;

    const docType = digitsOnly.length === 8 ? 'DNI' : 'RUC';
    const controller = new AbortController();
    setLookupState('loading');

    void lookupApi
      .resolveDocument(docType, digitsOnly, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) {
          return;
        }
        setLookupSource(result.source);
        if (result.display_name) {
          setCustomerName(result.display_name);
          setLookupState('found');
        } else {
          setLookupState('manual');
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) {
          return;
        }
        console.error('[CheckoutPanel] Non-blocking lookup error:', err);
        setLookupSource('FALLBACK_MANUAL');
        setLookupState('manual');
      });

    return () => controller.abort();
  }, [customerDni]);

  const buildSummaryLabel = (): string => {
    if (items.length === 0) return 'Pedido vacío';
    const first = `${items[0].quantity}x ${items[0].title}`;
    return items.length > 1 ? `${first} (+${items.length - 1} más)` : first;
  };

  const buildBasePayload = (): OrderCreateRequest | null => {
    setLocalValidationError(null);
    if (items.length === 0) {
      setLocalValidationError('Agrega al menos un producto al pedido.');
      return null;
    }

    const cleanedDni = customerDni.trim();
    if (cleanedDni && !/^\d{8}$|^\d{11}$/.test(cleanedDni)) {
      setLocalValidationError('El DNI debe tener 8 dígitos o el RUC 11 dígitos.');
      return null;
    }

    if (!isWaiter && !isInternal && numericDiscount > subtotal) {
      setLocalValidationError('El descuento global no puede superar el subtotal.');
      return null;
    }

    return {
      order_type: isWaiter && orderType === 'INTERNAL_CONSUMPTION' ? 'DINE_IN' : orderType,
      customer_name: customerName.trim() || null,
      customer_dni: cleanedDni || null,
      includes_garlic_bread: includesGarlicBread,
      customer_note: customerNote.trim() || null,
      discount_amount: isWaiter || isInternal ? '0.00' : formatMoney(numericDiscount),
      discount_reason: isWaiter || isInternal ? null : discountReason.trim() || null,
      items: items.map((item) => cartItemToOrderInput(item, orderType)),
      initial_payments: [],
    };
  };

  const handleQuickSubmit = (mode: 'PENDING' | 'EXACT_CASH' | 'EXACT_YAPE' | 'INTERNAL') => {
    const base = buildBasePayload();
    if (!base) {
      return;
    }

    let initialPayments: PaymentCreateInput[] = [];
    if (!isWaiter && !isInternal && total > 0) {
      if (mode === 'EXACT_CASH') {
        initialPayments = [
          {
            payment_method: 'CASH',
            amount: formatMoney(total),
            cash_received: formatMoney(total),
            change_via_yape: '0.00',
          },
        ];
      } else if (mode === 'EXACT_YAPE') {
        initialPayments = [
          {
            payment_method: 'YAPE',
            amount: formatMoney(total),
            mark_verified: false,
          },
        ];
      }
    }

    onSubmitOrder(
      { ...base, initial_payments: initialPayments },
      buildSummaryLabel(),
      formatMoney(total),
    );
  };

  const openCustomPaymentsSection = () => {
    setShowCustomPayments((prev) => {
      const next = !prev;
      if (next && paymentRows.length === 0) {
        setPaymentRows([createEmptyPaymentRow(formatMoney(total))]);
      }
      return next;
    });
  };

  const updatePaymentRow = (localId: string, patch: Partial<CustomPaymentRow>) => {
    setPaymentRows((prev) =>
      prev.map((row) => {
        if (row.localId !== localId) return row;
        const merged = { ...row, ...patch };
        if (patch.payment_method && patch.payment_method !== 'CASH') {
          merged.cash_received = '';
          merged.change_via_yape = '';
        }
        return merged;
      }),
    );
  };

  const addPaymentRow = () => {
    const covered = paymentRows.reduce((sum, r) => sum + (Number(r.amount) || 0), 0);
    const remaining = Math.max(0, total - covered);
    setPaymentRows((prev) => [...prev, createEmptyPaymentRow(formatMoney(remaining))]);
  };

  const removePaymentRow = (localId: string) => {
    setPaymentRows((prev) => prev.filter((r) => r.localId !== localId));
  };

  const handleSubmitCustomPayments = () => {
    const base = buildBasePayload();
    if (!base) {
      return;
    }

    const validatedPayments: PaymentCreateInput[] = [];
    let paymentSum = 0;

    for (const row of paymentRows) {
      const amountNum = Number(row.amount);
      if (Number.isNaN(amountNum) || amountNum <= 0) {
        setLocalValidationError('Cada pago debe tener un monto mayor a S/ 0.00.');
        return;
      }
      paymentSum += amountNum;

      if (row.payment_method === 'CASH') {
        const cashReceivedNum =
          row.cash_received.trim() === '' ? null : Number(row.cash_received);
        const yapeChangeNum =
          row.change_via_yape.trim() === '' ? 0 : Number(row.change_via_yape);

        if (cashReceivedNum !== null && (Number.isNaN(cashReceivedNum) || cashReceivedNum < 0)) {
          setLocalValidationError('El efectivo recibido ingresado no es válido.');
          return;
        }
        if (Number.isNaN(yapeChangeNum) || yapeChangeNum < 0) {
          setLocalValidationError('El vuelto por Yape no puede ser negativo.');
          return;
        }
        if (yapeChangeNum > 0 && cashReceivedNum === null) {
          setLocalValidationError('Ingresa el efectivo recibido para calcular el vuelto por Yape.');
          return;
        }
        if (cashReceivedNum !== null && cashReceivedNum - amountNum - yapeChangeNum < -0.001) {
          setLocalValidationError(
            'El vuelto por Yape más el monto cobrado no pueden superar el efectivo recibido.',
          );
          return;
        }

        validatedPayments.push({
          payment_method: 'CASH',
          amount: formatMoney(amountNum),
          cash_received: cashReceivedNum !== null ? formatMoney(cashReceivedNum) : null,
          change_via_yape: formatMoney(yapeChangeNum),
        });
      } else {
        validatedPayments.push({
          payment_method: row.payment_method,
          amount: formatMoney(amountNum),
        });
      }
    }

    if (paymentSum > total + 0.001) {
      setLocalValidationError('La suma de los pagos excede el total del pedido.');
      return;
    }

    onSubmitOrder(
      { ...base, initial_payments: validatedPayments },
      buildSummaryLabel(),
      formatMoney(total),
    );
  };

  return (
    <aside aria-label="Resumen y cobro del pedido" className="space-y-3">
      {/* Offline Pending Drafts Queue */}
      {pendingDrafts.length > 0 && (
        <Card className="border-warning/40 bg-warning-soft/50 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-warning">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              Borradores pendientes en IndexedDB ({pendingDrafts.length})
            </span>
          </div>
          <p className="mt-1 text-xs text-ink-muted">
            Conservan su identificador único para reenviar sin duplicar pedidos.
          </p>
          <div className="mt-2 space-y-2">
            {pendingDrafts.map((draft) => (
              <div
                key={draft.client_operation_id}
                className="rounded-lg border border-border bg-surface p-2.5 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-ink">{draft.summaryLabel}</span>
                  <span className="font-bold tabular-nums text-ink">
                    S/ {draft.estimatedTotal}
                  </span>
                </div>
                {draft.lastError && (
                  <p className="mt-1 text-[11px] text-danger">{draft.lastError}</p>
                )}
                <div className="mt-2 flex flex-wrap items-center justify-end gap-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => onDiscardDraft(draft.client_operation_id)}
                  >
                    Descartar
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    loading={retryingDraftId === draft.client_operation_id}
                    onClick={() => onRetryDraft(draft.client_operation_id)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    Reintentar envío
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card className="space-y-3 p-3.5">
        {/* Modality selector */}
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Modalidad
            </span>
            {items.length > 0 && (
              <button
                type="button"
                onClick={onClearCart}
                className="text-xs text-ink-muted underline hover:text-danger"
              >
                Limpiar pedido
              </button>
            )}
          </div>
          <div
            role="radiogroup"
            aria-label="Modalidad del pedido"
            className="grid grid-cols-2 gap-1.5"
          >
            {availableOrderTypes.map((type) => {
              const active = orderType === type;
              return (
                <button
                  key={type}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => onOrderTypeChange(type)}
                  className={`min-h-[40px] rounded-lg border px-2.5 text-xs font-semibold transition-colors lg:min-h-[34px] ${
                    active
                      ? 'border-primary bg-primary text-white'
                      : 'border-border bg-surface text-ink hover:bg-surface-muted'
                  }`}
                >
                  {ORDER_TYPE_UI_LABELS[type]}
                </button>
              );
            })}
          </div>
        </div>

        {/* Cart Items */}
        <div className="space-y-2 border-t border-border pt-2.5">
          {items.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border-strong bg-surface-muted/40 px-3 py-5 text-center text-xs text-ink-muted">
              Pulsa un tamaño <strong>[P] [M] [F]</strong> en la carta para armar el pedido.
            </div>
          ) : (
            <ul className="max-h-64 space-y-2 overflow-y-auto pr-0.5" aria-label="Ítems del pedido">
              {items.map((item) => {
                const lineTotal = computeCartItemLineTotal(item, isInternal);
                const isResellable = Boolean(item.resellable_item_id);
                const isPizza = isPizzaCategory(item.category);

                return (
                  <li
                    key={item.localId}
                    className="rounded-lg border border-border bg-surface-muted/40 p-2.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-ink">{item.title}</p>
                        {isResellable && item.resellable_prep_state && (
                          <Badge tone="warning" className="mt-1">
                            Pool · {PREP_STATE_UI_LABELS[item.resellable_prep_state]} (1 u.)
                          </Badge>
                        )}
                        {item.custom_base_ingredients.length > 0 && (
                          <p className="mt-0.5 text-[11px] text-ink-muted">
                            Base: {item.custom_base_ingredients.map((i) => i.name).join(', ')}
                          </p>
                        )}
                        {item.extra_cheese_qty === 1 && (
                          <p className="mt-0.5 text-[11px] text-primary-ink">
                            + Queso extra
                          </p>
                        )}
                      </div>
                      <span className="shrink-0 text-xs font-bold tabular-nums text-ink">
                        S/ {formatMoney(lineTotal)}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                      {/* Quantity stepper (locked at 1 for resellable pool items) */}
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          aria-label={`Disminuir cantidad de ${item.title}`}
                          disabled={isResellable || item.quantity <= 1}
                          onClick={() => onUpdateItemQty(item.localId, -1)}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-border bg-surface text-ink disabled:opacity-40"
                        >
                          <Minus className="h-3 w-3" aria-hidden="true" />
                        </button>
                        <span className="w-6 text-center text-xs font-semibold tabular-nums">
                          {item.quantity}
                        </span>
                        <button
                          type="button"
                          aria-label={`Aumentar cantidad de ${item.title}`}
                          disabled={isResellable}
                          title={
                            isResellable
                              ? 'Las pizzas del pool revendible son unitarias (cantidad 1)'
                              : undefined
                          }
                          onClick={() => onUpdateItemQty(item.localId, 1)}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-border bg-surface text-ink disabled:opacity-40"
                        >
                          <Plus className="h-3 w-3" aria-hidden="true" />
                        </button>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {isPizza && (
                          <label
                            className={`inline-flex cursor-pointer items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] font-medium ${
                              item.extra_cheese_qty === 1
                                ? 'border-primary bg-primary-soft text-primary-ink'
                                : 'border-border bg-surface text-ink-muted hover:text-ink'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={item.extra_cheese_qty === 1}
                              onChange={(e) =>
                                onToggleItemExtraCheese(item.localId, e.target.checked)
                              }
                              className="h-3.5 w-3.5 accent-[var(--accent-primary)]"
                            />
                            <span className="tabular-nums">
                              Queso extra (+S/ {formatMoney(item.extra_cheese_unit_price)})
                            </span>
                          </label>
                        )}
                        <button
                          type="button"
                          aria-label={`Quitar ${item.title}`}
                          onClick={() => onRemoveItem(item.localId)}
                          className="inline-flex h-7 w-7 items-center justify-center rounded text-ink-muted hover:bg-danger-soft hover:text-danger"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>

                    {/* Takeout / Pickup box toggle */}
                    {isPizza && isTakeoutOrPickup && (
                      <label className="mt-2 flex items-center gap-2 border-t border-border/60 pt-1.5 text-[11px] text-ink-muted">
                        <input
                          type="checkbox"
                          checked={item.includeBoxForTakeout}
                          onChange={(e) => onToggleItemBox(item.localId, e.target.checked)}
                          className="h-4 w-4 accent-[var(--accent-primary)]"
                        />
                        <span>Incluir caja (S/ 0.00)</span>
                      </label>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Garlic Bread Courtesy Toggle */}
        <label className="flex min-h-[38px] items-center justify-between gap-2 rounded-lg border border-border bg-surface-muted/40 px-3 py-1.5 text-xs font-medium text-ink">
          <span>Pan al ajo de cortesía</span>
          <input
            type="checkbox"
            checked={includesGarlicBread}
            onChange={(e) => setIncludesGarlicBread(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent-primary)]"
          />
        </label>

        {/* Customer DNI / RUC (Non-blocking Decolecta lookup) + Name + Note */}
        <div className="space-y-2 border-t border-border pt-2.5">
          <div className="grid grid-cols-5 gap-2">
            <div className="col-span-2">
              <label htmlFor="pos-customer-dni" className="mb-0.5 block text-[11px] font-medium text-ink-muted">
                DNI / RUC (opc.)
              </label>
              <div className="relative">
                <input
                  id="pos-customer-dni"
                  type="text"
                  inputMode="numeric"
                  maxLength={11}
                  value={customerDni}
                  onChange={(e) => setCustomerDni(e.target.value.replace(/\D/g, ''))}
                  placeholder="8 u 11 dígitos"
                  className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 pr-7 text-xs tabular-nums text-ink focus:border-primary focus:outline-none"
                />
                {lookupState === 'loading' && (
                  <Search
                    aria-label="Consultando documento"
                    className="absolute top-2.5 right-2 h-3.5 w-3.5 animate-pulse text-primary-ink"
                  />
                )}
              </div>
            </div>

            <div className="col-span-3">
              <label htmlFor="pos-customer-name" className="mb-0.5 block text-[11px] font-medium text-ink-muted">
                Nombre / Razón social
              </label>
              <input
                id="pos-customer-name"
                type="text"
                maxLength={200}
                value={customerName}
                onChange={(e) => setCustomerName(e.target.value)}
                placeholder="Opcional o manual"
                className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs text-ink focus:border-primary focus:outline-none"
              />
            </div>
          </div>

          {lookupState === 'found' && lookupSource && (
            <p className="text-[11px] text-success">
              Autocompletado desde {lookupSource === 'CACHE' ? 'caché local' : 'Decolecta'}.
            </p>
          )}
          {lookupState === 'manual' && (
            <p className="text-[11px] text-ink-muted">
              Sin coincidencia automática: puedes escribir el nombre manualmente sin bloqueo.
            </p>
          )}

          <div>
            <label htmlFor="pos-customer-note" className="mb-0.5 block text-[11px] font-medium text-ink-muted">
              Nota para cocina / cliente (opcional)
            </label>
            <input
              id="pos-customer-note"
              type="text"
              maxLength={1000}
              value={customerNote}
              onChange={(e) => setCustomerNote(e.target.value)}
              placeholder="Ej. Sin cebolla, bien dorada"
              className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs text-ink focus:border-primary focus:outline-none"
            />
          </div>
        </div>

        {/* Global Discount (Hidden for WAITER and INTERNAL_CONSUMPTION) */}
        {!isWaiter && !isInternal && (
          <div className="grid grid-cols-5 gap-2 border-t border-border pt-2.5">
            <div className="col-span-2">
              <label htmlFor="pos-discount-amount" className="mb-0.5 block text-[11px] font-medium text-ink-muted">
                Descuento global (S/)
              </label>
              <input
                id="pos-discount-amount"
                type="number"
                inputMode="decimal"
                min="0"
                step="0.50"
                value={discountAmount}
                onChange={(e) => setDiscountAmount(e.target.value)}
                placeholder="0.00"
                className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs tabular-nums text-ink focus:border-primary focus:outline-none"
              />
            </div>
            <div className="col-span-3">
              <label htmlFor="pos-discount-reason" className="mb-0.5 block text-[11px] font-medium text-ink-muted">
                Motivo descuento
              </label>
              <input
                id="pos-discount-reason"
                type="text"
                maxLength={200}
                value={discountReason}
                onChange={(e) => setDiscountReason(e.target.value)}
                placeholder="Ej. Promo cliente frecuente"
                className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs text-ink focus:border-primary focus:outline-none"
              />
            </div>
          </div>
        )}

        {/* Totals */}
        <div className="space-y-1 border-t border-border pt-2.5 text-sm">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>Subtotal</span>
            <span className="tabular-nums">S/ {formatMoney(subtotal)}</span>
          </div>
          {!isWaiter && !isInternal && numericDiscount > 0 && (
            <div className="flex items-center justify-between text-xs text-primary-ink">
              <span>Descuento global</span>
              <span className="tabular-nums">-S/ {formatMoney(numericDiscount)}</span>
            </div>
          )}
          <div className="flex items-center justify-between text-base font-bold text-ink">
            <span>{isInternal ? 'Consumo interno' : 'Total a cobrar'}</span>
            <span className="tabular-nums" data-testid="pos-checkout-total">
              S/ {formatMoney(total)}
            </span>
          </div>
        </div>

        {/* Inline Validation or Submission Errors */}
        {(localValidationError || submitError) && (
          <div
            role="alert"
            className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
          >
            {localValidationError ?? submitError}
          </div>
        )}

        {/* Fast-path 2nd-interaction buttons */}
        {isWaiter ? (
          <div className="space-y-2 pt-1">
            <Button
              variant="primary"
              className="w-full"
              disabled={items.length === 0}
              loading={submitting}
              onClick={() => handleQuickSubmit('PENDING')}
            >
              <Clock className="h-4 w-4" aria-hidden="true" />
              Enviar a Cocina - Pago Pendiente
            </Button>
          </div>
        ) : isInternal ? (
          <div className="space-y-2 pt-1">
            <Button
              variant="primary"
              className="w-full"
              disabled={items.length === 0}
              loading={submitting}
              onClick={() => handleQuickSubmit('INTERNAL')}
            >
              <UtensilsCrossed className="h-4 w-4" aria-hidden="true" />
              Registrar Consumo Interno (S/ 0.00)
            </Button>
          </div>
        ) : (
          <div className="space-y-2 pt-1">
            <div className="grid grid-cols-2 gap-2">
              <Button
                variant="success"
                disabled={items.length === 0}
                loading={submitting}
                onClick={() => handleQuickSubmit('EXACT_CASH')}
              >
                <Banknote className="h-4 w-4" aria-hidden="true" />
                Cobrar Efectivo
              </Button>

              <Button
                variant="primary"
                disabled={items.length === 0}
                loading={submitting}
                onClick={() => handleQuickSubmit('EXACT_YAPE')}
                className="bg-yape hover:opacity-90"
              >
                <Smartphone className="h-4 w-4" aria-hidden="true" />
                Cobrar Yape
              </Button>
            </div>

            <Button
              variant="secondary"
              size="sm"
              className="w-full"
              disabled={items.length === 0}
              loading={submitting}
              onClick={() => handleQuickSubmit('PENDING')}
            >
              <Clock className="h-4 w-4" aria-hidden="true" />
              Enviar a Cocina - Pago Pendiente
            </Button>

            {/* Expandable Custom / Split / Cash-Change-via-Yape Calculator */}
            <div className="border-t border-border pt-2">
              <button
                type="button"
                aria-expanded={showCustomPayments}
                onClick={openCustomPaymentsSection}
                className="flex w-full items-center justify-between text-xs font-semibold text-primary-ink hover:underline"
              >
                <span>Pago mixto / Vuelto por Yape / Otro método</span>
                {showCustomPayments ? (
                  <ChevronUp className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-4 w-4" aria-hidden="true" />
                )}
              </button>

              {showCustomPayments && (
                <div className="mt-2.5 space-y-2.5">
                  {paymentRows.map((row, idx) => {
                    const amountNum = Number(row.amount) || 0;
                    const cashRecNum =
                      row.cash_received.trim() === '' ? null : Number(row.cash_received);
                    const yapeChangeNum =
                      row.change_via_yape.trim() === '' ? 0 : Number(row.change_via_yape);
                    const totalChange =
                      cashRecNum !== null && cashRecNum > amountNum
                        ? cashRecNum - amountNum
                        : 0;
                    const physicalChange =
                      cashRecNum !== null ? cashRecNum - amountNum - yapeChangeNum : 0;
                    const invalidYapeChange = cashRecNum !== null && physicalChange < -0.001;

                    return (
                      <div
                        key={row.localId}
                        className="space-y-2 rounded-lg border border-border bg-surface-muted/40 p-2.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-semibold text-ink-muted">
                            Pago #{idx + 1}
                          </span>
                          {paymentRows.length > 1 && (
                            <button
                              type="button"
                              onClick={() => removePaymentRow(row.localId)}
                              className="text-[11px] text-danger hover:underline"
                            >
                              Quitar
                            </button>
                          )}
                        </div>

                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label
                              htmlFor={`pay-method-${row.localId}`}
                              className="mb-0.5 block text-[11px] text-ink-muted"
                            >
                              Método
                            </label>
                            <select
                              id={`pay-method-${row.localId}`}
                              value={row.payment_method}
                              onChange={(e) =>
                                updatePaymentRow(row.localId, {
                                  payment_method: e.target.value as PaymentMethod,
                                })
                              }
                              className="min-h-[36px] w-full rounded-md border border-border bg-surface px-2 text-xs text-ink"
                            >
                              {(['CASH', 'YAPE', 'BANK_TRANSFER', 'CARD'] as PaymentMethod[]).map(
                                (m) => (
                                  <option key={m} value={m}>
                                    {PAYMENT_METHOD_LABELS[m]}
                                  </option>
                                ),
                              )}
                            </select>
                          </div>

                          <div>
                            <label
                              htmlFor={`pay-amount-${row.localId}`}
                              className="mb-0.5 block text-[11px] text-ink-muted"
                            >
                              Monto a aplicar (S/)
                            </label>
                            <input
                              id={`pay-amount-${row.localId}`}
                              type="number"
                              inputMode="decimal"
                              min="0.10"
                              step="0.50"
                              value={row.amount}
                              onChange={(e) =>
                                updatePaymentRow(row.localId, { amount: e.target.value })
                              }
                              className="min-h-[36px] w-full rounded-md border border-border bg-surface px-2 text-xs tabular-nums text-ink"
                            />
                          </div>
                        </div>

                        {row.payment_method === 'CASH' && (
                          <div className="space-y-1.5 border-t border-border/60 pt-2">
                            <div className="grid grid-cols-2 gap-2">
                              <div>
                                <label
                                  htmlFor={`pay-cash-received-${row.localId}`}
                                  className="mb-0.5 block text-[11px] text-ink-muted"
                                >
                                  Efectivo recibido (S/)
                                </label>
                                <input
                                  id={`pay-cash-received-${row.localId}`}
                                  type="number"
                                  inputMode="decimal"
                                  min="0"
                                  step="0.50"
                                  value={row.cash_received}
                                  onChange={(e) =>
                                    updatePaymentRow(row.localId, {
                                      cash_received: e.target.value,
                                    })
                                  }
                                  placeholder="Ej. 50.00"
                                  className="min-h-[36px] w-full rounded-md border border-border bg-surface px-2 text-xs tabular-nums text-ink"
                                />
                              </div>

                              {totalChange > 0 && (
                                <div>
                                  <label
                                    htmlFor={`pay-yape-change-${row.localId}`}
                                    className="mb-0.5 block text-[11px] text-yape"
                                  >
                                    De los cuales por Yape (S/)
                                  </label>
                                  <input
                                    id={`pay-yape-change-${row.localId}`}
                                    type="number"
                                    inputMode="decimal"
                                    min="0"
                                    step="0.50"
                                    value={row.change_via_yape}
                                    onChange={(e) =>
                                      updatePaymentRow(row.localId, {
                                        change_via_yape: e.target.value,
                                      })
                                    }
                                    placeholder="0.00"
                                    className="min-h-[36px] w-full rounded-md border border-yape/40 bg-surface px-2 text-xs tabular-nums text-ink"
                                  />
                                </div>
                              )}
                            </div>

                            {totalChange > 0 && (
                              <div className="space-y-0.5 rounded-md bg-surface px-2.5 py-1.5 text-[11px]">
                                <div className="flex justify-between">
                                  <span className="text-ink-muted">Vuelto total:</span>
                                  <strong className="tabular-nums text-ink">
                                    S/ {formatMoney(totalChange)}
                                  </strong>
                                </div>
                                <div className="flex justify-between">
                                  <span className="text-ink-muted">Vuelto físico a entregar:</span>
                                  <strong
                                    className={`tabular-nums ${
                                      invalidYapeChange ? 'text-danger' : 'text-success'
                                    }`}
                                  >
                                    S/ {formatMoney(Math.max(0, physicalChange))}
                                  </strong>
                                </div>
                                {invalidYapeChange && (
                                  <p role="alert" className="text-danger">
                                    El vuelto por Yape excede el vuelto total disponible.
                                  </p>
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}

                  <div className="flex items-center justify-between gap-2">
                    <Button variant="ghost" size="sm" onClick={addPaymentRow}>
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      Agregar otro pago
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={items.length === 0 || paymentRows.length === 0}
                      loading={submitting}
                      onClick={handleSubmitCustomPayments}
                    >
                      Confirmar cobro
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </Card>
    </aside>
  );
}
