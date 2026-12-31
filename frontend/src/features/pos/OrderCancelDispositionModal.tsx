import { useEffect, useMemo, useState } from 'react';
import { ApiError } from '../../api/httpClient';
import { ordersApi } from '../../api/ordersApi';
import type {
  OrderDetailResponse,
  OrderSummaryResponse,
  PizzaCancelAction,
  PizzaUnitDispositionInput,
  PrepState,
} from '../../api/types';
import { Badge, Button, Modal } from '../../components/ui';
import { formatOrderNumber, isPizzaCategory } from './posTypes';

interface PhysicalPizzaUnit {
  key: string;
  orderItemId: string;
  unitIndex: number;
  totalUnitsForItem: number;
  itemName: string;
  isFromPool: boolean;
}

type DispositionChoice =
  | 'RETURN_STOCK'
  | 'RESELLABLE_UNBAKED'
  | 'RESELLABLE_BAKED'
  | 'WASTE';

export interface OrderCancelDispositionModalProps {
  open: boolean;
  order: OrderSummaryResponse | null;
  onClose: () => void;
  onCancelled: (detail: OrderDetailResponse) => void;
}

export function OrderCancelDispositionModal({
  open,
  order,
  onClose,
  onCancelled,
}: OrderCancelDispositionModalProps) {
  const [reason, setReason] = useState('');
  const [returnBoxes, setReturnBoxes] = useState(true);
  const [choices, setChoices] = useState<Record<string, DispositionChoice>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Break down every physical pizza unit individually (quantity=2 -> 2 independent rows)
  const physicalUnits = useMemo<PhysicalPizzaUnit[]>(() => {
    if (!order) return [];
    const units: PhysicalPizzaUnit[] = [];
    for (const item of order.items) {
      if (!isPizzaCategory(item.product_category)) {
        continue;
      }
      for (let unitIdx = 0; unitIdx < item.quantity; unitIdx += 1) {
        units.push({
          key: `${item.id}::${unitIdx}`,
          orderItemId: item.id,
          unitIndex: unitIdx,
          totalUnitsForItem: item.quantity,
          itemName: item.item_name_snapshot,
          isFromPool: Boolean(item.resold_from_resellable_id),
        });
      }
    }
    return units;
  }, [order]);

  const hasDeductedBoxes = useMemo(
    () => Boolean(order?.items.some((item) => item.deduct_box)),
    [order],
  );

  useEffect(() => {
    if (open && order) {
      setReason('');
      setReturnBoxes(true);
      setChoices({});
      setError(null);
    }
  }, [open, order]);

  if (!order) {
    return null;
  }

  const allUnitsChosen = physicalUnits.every((u) => Boolean(choices[u.key]));

  const handleSubmit = async () => {
    const cleanedReason = reason.trim();
    if (!cleanedReason) {
      setError('Debes indicar el motivo de la anulación.');
      return;
    }
    if (!allUnitsChosen) {
      setError('Elige un destino para cada unidad física de pizza antes de confirmar.');
      return;
    }

    const pizzaDispositions: PizzaUnitDispositionInput[] = physicalUnits.map((u) => {
      const selected = choices[u.key];
      let action: PizzaCancelAction = 'RETURN_STOCK';
      let prepState: PrepState | null = null;

      if (selected === 'RESELLABLE_UNBAKED') {
        action = 'RESELLABLE_POOL';
        prepState = 'UNBAKED';
      } else if (selected === 'RESELLABLE_BAKED') {
        action = 'RESELLABLE_POOL';
        prepState = 'BAKED';
      } else if (selected === 'WASTE') {
        action = 'WASTE';
      }

      return {
        order_item_id: u.orderItemId,
        unit_index: u.unitIndex,
        action,
        prep_state: prepState,
      };
    });

    setSubmitting(true);
    setError(null);
    try {
      const detail = await ordersApi.cancelOrder(order.id, {
        reason: cleanedReason,
        pizza_dispositions: pizzaDispositions,
        return_boxes: returnBoxes,
      });
      onCancelled(detail);
      onClose();
    } catch (err) {
      console.error('[OrderCancelDispositionModal] Failed to cancel order:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo anular el pedido. Intenta nuevamente.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Anular pedido ${formatOrderNumber(order.order_number)}`}
      description="Decide el destino de cada pizza física individualmente. Los pagos activos del pedido se anularán automáticamente."
      onClose={() => {
        if (!submitting) onClose();
      }}
      footer={
        <>
          <Button variant="secondary" size="sm" disabled={submitting} onClick={onClose}>
            Cancelar
          </Button>
          <Button
            variant="danger"
            size="sm"
            loading={submitting}
            disabled={!reason.trim() || !allUnitsChosen}
            onClick={() => void handleSubmit()}
          >
            Confirmar anulación
          </Button>
        </>
      }
    >
      <div className="max-h-[70vh] space-y-4 overflow-y-auto pr-0.5">
        {error && (
          <div
            role="alert"
            className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
          >
            {error}
          </div>
        )}

        <div>
          <label htmlFor="cancel-order-reason" className="mb-1 block text-xs font-semibold text-ink">
            Motivo de anulación *
          </label>
          <input
            id="cancel-order-reason"
            type="text"
            maxLength={500}
            required
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Ej. Cliente canceló antes de hornear"
            className="min-h-[40px] w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink focus:border-primary focus:outline-none"
          />
        </div>

        {physicalUnits.length > 0 && (
          <div className="space-y-2.5">
            <p className="text-xs font-semibold text-ink">
              Destino por unidad física ({physicalUnits.length}{' '}
              {physicalUnits.length === 1 ? 'pizza' : 'pizzas'})
            </p>

            {physicalUnits.map((unit) => {
              const selected = choices[unit.key];
              return (
                <fieldset
                  key={unit.key}
                  className="rounded-lg border border-border bg-surface-muted/40 p-2.5"
                >
                  <legend className="flex items-center gap-2 px-1 text-xs font-semibold text-ink">
                    <span>
                      {unit.itemName} — Unidad {unit.unitIndex + 1} de {unit.totalUnitsForItem}
                    </span>
                    {unit.isFromPool && <Badge tone="warning">Del pool</Badge>}
                  </legend>

                  <div className="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {(
                      [
                        { value: 'RETURN_STOCK', label: 'Devolver a stock' },
                        {
                          value: 'RESELLABLE_UNBAKED',
                          label: 'Pool revendible (Sin hornear)',
                        },
                        {
                          value: 'RESELLABLE_BAKED',
                          label: 'Pool revendible (Horneada)',
                        },
                        { value: 'WASTE', label: 'Registrar como merma' },
                      ] as const
                    ).map((opt) => (
                      <label
                        key={opt.value}
                        className={`flex min-h-[36px] cursor-pointer items-center gap-2 rounded-md border px-2 py-1 text-xs transition-colors ${
                          selected === opt.value
                            ? 'border-primary bg-primary-soft font-semibold text-primary-ink'
                            : 'border-border bg-surface text-ink hover:bg-surface-muted'
                        }`}
                      >
                        <input
                          type="radio"
                          name={`disp-${unit.key}`}
                          value={opt.value}
                          checked={selected === opt.value}
                          onChange={() =>
                            setChoices((prev) => ({ ...prev, [unit.key]: opt.value }))
                          }
                          className="accent-[var(--accent-primary)]"
                        />
                        <span>{opt.label}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              );
            })}
          </div>
        )}

        {hasDeductedBoxes && (
          <label className="flex items-center gap-2 rounded-lg border border-border bg-surface-muted/40 px-3 py-2 text-xs text-ink">
            <input
              type="checkbox"
              checked={returnBoxes}
              onChange={(e) => setReturnBoxes(e.target.checked)}
              className="h-4 w-4 accent-[var(--accent-primary)]"
            />
            <span>Devolver las cajas descontadas al inventario</span>
          </label>
        )}
      </div>
    </Modal>
  );
}
