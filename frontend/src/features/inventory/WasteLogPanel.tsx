import { useState, type FormEvent } from 'react';
import { Info, PlusCircle, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import { resellablesApi } from '../../api/resellablesApi';
import type {
  GeneralWasteType,
  ResellableItemResponse,
  TrackedIngredientSummary,
  WasteLogResponse,
} from '../../api/types';
import { Badge, Button, Card, EmptyState, Modal } from '../../components/ui';

export interface WasteLogPanelProps {
  resellables: ResellableItemResponse[];
  wasteLogs: WasteLogResponse[];
  trackedIngredients: TrackedIngredientSummary[];
  onRefresh: () => Promise<void>;
}

const WASTE_TYPE_LABELS: Record<string, string> = {
  DOUGH_EXPIRED: 'Masa vencida',
  DOUGH_DAMAGED: 'Masa dañada',
  BOX_DAMAGED: 'Caja dañada',
  RESELLABLE_DISCARD: 'Pool revendible descartado',
  INGREDIENT_SPOILED: 'Ingrediente malogrado',
  OTHER: 'Otra merma',
};

export function WasteLogPanel({
  resellables,
  wasteLogs,
  trackedIngredients,
  onRefresh,
}: WasteLogPanelProps) {
  // General informative waste log form
  const [wasteType, setWasteType] = useState<GeneralWasteType>('OTHER');
  const [ingredientId, setIngredientId] = useState('');
  const [quantity, setQuantity] = useState('1');
  const [estimatedCost, setEstimatedCost] = useState('');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Resellable discard modal
  const [discardTarget, setDiscardTarget] = useState<ResellableItemResponse | null>(null);
  const [discardReason, setDiscardReason] = useState('No vendida al cierre de jornada');
  const [discardCost, setDiscardCost] = useState('');
  const [discarding, setDiscarding] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);

  const handleCreateWasteLog = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);
    const parsedQty = Number(quantity);
    if (!Number.isFinite(parsedQty) || parsedQty <= 0) {
      setFormError('Ingresa una cantidad mayor a 0.');
      return;
    }
    if (!reason.trim()) {
      setFormError('Describe el motivo de la merma.');
      return;
    }
    if (wasteType === 'INGREDIENT_SPOILED' && !ingredientId) {
      setFormError('Selecciona el ingrediente afectado.');
      return;
    }

    const parsedCost = estimatedCost.trim() !== '' ? Number(estimatedCost) : null;
    setSubmitting(true);
    try {
      await inventoryApi.createWasteLog({
        waste_type: wasteType,
        quantity: parsedQty.toFixed(2),
        reason: reason.trim(),
        ingredient_id: wasteType === 'INGREDIENT_SPOILED' ? ingredientId : null,
        estimated_cost: parsedCost !== null ? parsedCost.toFixed(2) : null,
      });
      setReason('');
      setEstimatedCost('');
      setQuantity('1');
      await onRefresh();
    } catch (err) {
      console.error('[WasteLogPanel] Failed to create waste log:', err);
      setFormError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo registrar la merma informativa.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleDiscardResellable = async (event: FormEvent) => {
    event.preventDefault();
    if (!discardTarget) {
      return;
    }
    if (!discardReason.trim()) {
      setDiscardError('Indica el motivo del descarte.');
      return;
    }
    const parsedCost = discardCost.trim() !== '' ? Number(discardCost) : null;

    setDiscarding(true);
    setDiscardError(null);
    try {
      await resellablesApi.discardResellable(discardTarget.id, {
        reason: discardReason.trim(),
        estimated_cost: parsedCost !== null ? parsedCost.toFixed(2) : null,
      });
      setDiscardTarget(null);
      await onRefresh();
    } catch (err) {
      console.error('[WasteLogPanel] Failed to discard resellable:', err);
      setDiscardError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo descartar la pizza del pool revendible.',
      );
    } finally {
      setDiscarding(false);
    }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {/* Pool revendible sobrante */}
      <Card
        title="Pool revendible disponible"
        description="Pizzas recuperadas de cancelaciones. Si no se revenden al cierre, descártalas a merma."
        actions={
          <Badge tone={resellables.length > 0 ? 'warning' : 'success'}>
            {resellables.length} disponible{resellables.length === 1 ? '' : 's'}
          </Badge>
        }
      >
        {resellables.length === 0 ? (
          <EmptyState
            title="Pool revendible vacío"
            description="No hay pizzas físicas pendientes de reventa en esta jornada."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Pizzas disponibles en pool revendible">
            {resellables.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium text-ink">
                    {item.item_description_snapshot}
                  </p>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
                    <Badge tone="neutral">{item.size_code}</Badge>
                    <Badge tone={item.prep_state === 'BAKED' ? 'warning' : 'neutral'}>
                      {item.prep_state === 'BAKED' ? 'Horneada' : 'Sin hornear'}
                    </Badge>
                    <span className="tabular-nums">Sugerido S/ {item.suggested_price}</span>
                  </div>
                </div>

                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => {
                    setDiscardTarget(item);
                    setDiscardReason('No vendida al cierre de jornada');
                    setDiscardCost('');
                    setDiscardError(null);
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Descartar a merma
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {/* Registro informativo de mermas */}
      <Card
        title="Registro de mermas"
        description="Control operativo de pérdidas. Las mermas son estrictamente informativas."
      >
        <div className="mb-3 flex items-start gap-2 rounded-lg border border-border bg-surface-muted/60 px-3 py-2 text-xs text-ink-muted">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary-ink" aria-hidden="true" />
          <span>
            Las mermas registradas aquí son <strong>informativas y no descuentan dinero de caja</strong>.
          </span>
        </div>

        <form onSubmit={(e) => void handleCreateWasteLog(e)} className="grid gap-2.5 sm:grid-cols-12">
          <div className="sm:col-span-5">
            <label htmlFor="waste-type" className="mb-1 block text-xs font-medium text-ink">
              Tipo
            </label>
            <select
              id="waste-type"
              value={wasteType}
              onChange={(e) => setWasteType(e.target.value as GeneralWasteType)}
              className="h-10 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
            >
              <option value="OTHER">Otra merma</option>
              <option value="INGREDIENT_SPOILED">Ingrediente malogrado</option>
            </select>
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="waste-qty" className="mb-1 block text-xs font-medium text-ink">
              Cantidad
            </label>
            <input
              id="waste-qty"
              type="number"
              step="0.01"
              min="0.01"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              required
              className="h-10 w-full rounded-lg border border-border bg-surface px-2.5 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-4">
            <label htmlFor="waste-cost" className="mb-1 block text-xs font-medium text-ink">
              Costo est. S/ (opc.)
            </label>
            <input
              id="waste-cost"
              type="number"
              step="0.01"
              min="0"
              value={estimatedCost}
              onChange={(e) => setEstimatedCost(e.target.value)}
              placeholder="0.00"
              className="h-10 w-full rounded-lg border border-border bg-surface px-2.5 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          {wasteType === 'INGREDIENT_SPOILED' && (
            <div className="sm:col-span-12">
              <label htmlFor="waste-ingredient" className="mb-1 block text-xs font-medium text-ink">
                Ingrediente
              </label>
              <select
                id="waste-ingredient"
                value={ingredientId}
                onChange={(e) => setIngredientId(e.target.value)}
                required
                className="h-10 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
              >
                <option value="">Selecciona un ingrediente...</option>
                {trackedIngredients.map((ing) => (
                  <option key={ing.id} value={ing.id}>
                    {ing.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="sm:col-span-8">
            <label htmlFor="waste-reason" className="mb-1 block text-xs font-medium text-ink">
              Motivo
            </label>
            <input
              id="waste-reason"
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Ej. Queso abierto vencido / pizza caída"
              maxLength={500}
              required
              className="h-10 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="flex items-end sm:col-span-4">
            <Button type="submit" size="sm" loading={submitting} className="w-full">
              <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
              Registrar merma
            </Button>
          </div>

          {formError && (
            <p role="alert" className="text-xs text-danger sm:col-span-12">
              {formError}
            </p>
          )}
        </form>

        <div className="mt-4 border-t border-border pt-3">
          {wasteLogs.length === 0 ? (
            <EmptyState
              title="Sin mermas registradas"
              description="No hay registros de merma en la jornada actual."
            />
          ) : (
            <ul className="divide-y divide-border" aria-label="Historial de mermas">
              {wasteLogs.map((log) => (
                <li
                  key={log.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone="neutral">
                        {WASTE_TYPE_LABELS[log.waste_type] ?? log.waste_type}
                      </Badge>
                      <span className="font-medium text-ink">{log.reason}</span>
                    </div>
                    <p className="mt-0.5 tabular-nums text-ink-muted">
                      Cantidad: {log.quantity} · Fecha: {log.business_date}
                    </p>
                  </div>
                  {log.estimated_cost && (
                    <span className="font-medium tabular-nums text-ink-muted">
                      Est. S/ {log.estimated_cost}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>

      <Modal
        open={discardTarget !== null}
        onClose={() => setDiscardTarget(null)}
        title="Descartar pizza del pool revendible"
        description={discardTarget ? discardTarget.item_description_snapshot : undefined}
      >
        <form onSubmit={(e) => void handleDiscardResellable(e)} className="space-y-3">
          <div>
            <label
              htmlFor="resellable-discard-reason"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Motivo del descarte
            </label>
            <input
              id="resellable-discard-reason"
              type="text"
              value={discardReason}
              onChange={(e) => setDiscardReason(e.target.value)}
              required
              maxLength={500}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>
          <div>
            <label
              htmlFor="resellable-discard-cost"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Costo estimado S/ (opc.)
            </label>
            <input
              id="resellable-discard-cost"
              type="number"
              step="0.01"
              min="0"
              value={discardCost}
              onChange={(e) => setDiscardCost(e.target.value)}
              placeholder="0.00"
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>
          {discardError && (
            <p role="alert" className="text-xs text-danger">
              {discardError}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setDiscardTarget(null)}
            >
              Cancelar
            </Button>
            <Button type="submit" variant="danger" loading={discarding}>
              Confirmar descarte
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
