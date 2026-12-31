import { useState, type FormEvent } from 'react';
import { Package } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import type {
  BoxMovementInputType,
  BoxStockSummary,
  SizeCode,
} from '../../api/types';
import { Badge, Button, Card } from '../../components/ui';

export interface BoxStockPanelProps {
  boxStocks: BoxStockSummary[];
  onRefresh: () => Promise<void>;
}

const SIZE_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

export function BoxStockPanel({ boxStocks, onRefresh }: BoxStockPanelProps) {
  const [sizeCode, setSizeCode] = useState<SizeCode>('FAMILIAR');
  const [movementType, setMovementType] = useState<BoxMovementInputType>('RESTOCK');
  const [quantity, setQuantity] = useState('50');
  const [notes, setNotes] = useState('');
  const [estimatedCost, setEstimatedCost] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const parsed = Math.trunc(Number(quantity));
    if (!Number.isFinite(parsed) || parsed === 0) {
      setError('Ingresa una cantidad distinta de 0.');
      return;
    }

    let delta = parsed;
    if (movementType === 'RESTOCK') {
      delta = Math.abs(parsed);
    } else if (movementType === 'DAMAGED') {
      delta = -Math.abs(parsed);
    }

    const parsedCost =
      movementType === 'DAMAGED' && estimatedCost.trim() !== ''
        ? Number(estimatedCost)
        : null;

    setSubmitting(true);
    try {
      await inventoryApi.registerBoxMovement({
        size_code: sizeCode,
        movement_type: movementType,
        quantity_delta: delta,
        notes: notes.trim() || null,
        estimated_cost: parsedCost !== null ? parsedCost.toFixed(2) : null,
      });
      setNotes('');
      setEstimatedCost('');
      await onRefresh();
    } catch (err) {
      console.error('[BoxStockPanel] Failed to register box movement:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo registrar el movimiento de cajas.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card
      title="Cajas por tamaño"
      description="Registra ingresos de envíos, bajas por cajas dañadas o ajustes de conteo."
    >
      <div className="mb-4 grid grid-cols-3 gap-2.5">
        {boxStocks.map((box) => {
          const isNegative = box.current_stock < 0;
          const isLow = box.current_stock <= box.min_stock_alert;
          return (
            <div
              key={box.id}
              className="rounded-lg border border-border bg-surface-muted/40 p-2.5"
            >
              <p className="text-xs font-medium text-ink-muted">
                {SIZE_LABELS[box.size_code]}
              </p>
              <div className="mt-1 flex items-center justify-between">
                <span className="text-lg font-bold tabular-nums text-ink">
                  {box.current_stock}
                </span>
                <Badge tone={isNegative ? 'danger' : isLow ? 'warning' : 'success'}>
                  Mín {box.min_stock_alert}
                </Badge>
              </div>
            </div>
          );
        })}
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="grid gap-3 sm:grid-cols-12">
        <div className="sm:col-span-3">
          <label htmlFor="box-size" className="mb-1 block text-xs font-medium text-ink">
            Tamaño
          </label>
          <select
            id="box-size"
            value={sizeCode}
            onChange={(e) => setSizeCode(e.target.value as SizeCode)}
            className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
          >
            <option value="PERSONAL">Personal</option>
            <option value="MEDIUM">Mediana</option>
            <option value="FAMILIAR">Familiar</option>
          </select>
        </div>

        <div className="sm:col-span-4">
          <label htmlFor="box-type" className="mb-1 block text-xs font-medium text-ink">
            Movimiento
          </label>
          <select
            id="box-type"
            value={movementType}
            onChange={(e) => setMovementType(e.target.value as BoxMovementInputType)}
            className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
          >
            <option value="RESTOCK">Ingreso de envío (+)</option>
            <option value="DAMAGED">Caja dañada / merma (-)</option>
            <option value="ADJUSTMENT">Ajuste manual (+/-)</option>
          </select>
        </div>

        <div className="sm:col-span-2">
          <label htmlFor="box-qty" className="mb-1 block text-xs font-medium text-ink">
            Cantidad
          </label>
          <input
            id="box-qty"
            type="number"
            step="1"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            required
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
          />
        </div>

        <div className="sm:col-span-3">
          <label htmlFor="box-notes" className="mb-1 block text-xs font-medium text-ink">
            Nota (opc.)
          </label>
          <input
            id="box-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Proveedor o motivo"
            maxLength={500}
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
          />
        </div>

        {movementType === 'DAMAGED' && (
          <div className="sm:col-span-4">
            <label htmlFor="box-cost" className="mb-1 block text-xs font-medium text-ink">
              Costo estimado merma S/ (opc.)
            </label>
            <input
              id="box-cost"
              type="number"
              step="0.01"
              min="0"
              value={estimatedCost}
              onChange={(e) => setEstimatedCost(e.target.value)}
              placeholder="0.00"
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>
        )}

        {error && (
          <p role="alert" className="text-xs text-danger sm:col-span-12">
            {error}
          </p>
        )}

        <div className="flex justify-end sm:col-span-12">
          <Button type="submit" size="sm" loading={submitting}>
            <Package className="h-4 w-4" aria-hidden="true" />
            Registrar movimiento
          </Button>
        </div>
      </form>
    </Card>
  );
}
