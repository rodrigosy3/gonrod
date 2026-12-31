import { useState, type FormEvent } from 'react';
import { Scale, Weight } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import type { TrackedIngredientSummary } from '../../api/types';
import { Badge, Button, Card, EmptyState, Modal } from '../../components/ui';
import { CheeseMoldsModal } from './CheeseMoldsModal';

export interface TrackedIngredientsPanelProps {
  ingredients: TrackedIngredientSummary[];
  canReconcile: boolean;
  onRefresh: () => Promise<void>;
}

export function TrackedIngredientsPanel({
  ingredients,
  canReconcile,
  onRefresh,
}: TrackedIngredientsPanelProps) {
  const [moldsTarget, setMoldsTarget] = useState<TrackedIngredientSummary | null>(null);
  const [reconcileTarget, setReconcileTarget] = useState<TrackedIngredientSummary | null>(null);
  const [countedStock, setCountedStock] = useState('');
  const [reconcileNotes, setReconcileNotes] = useState('');
  const [reconcileSubmitting, setReconcileSubmitting] = useState(false);
  const [reconcileError, setReconcileError] = useState<string | null>(null);

  const openReconcileModal = (ingredient: TrackedIngredientSummary) => {
    setReconcileTarget(ingredient);
    setCountedStock(String(Math.max(0, ingredient.current_stock)));
    setReconcileNotes('');
    setReconcileError(null);
  };

  const handleReconcileSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!reconcileTarget) {
      return;
    }
    const parsed = Math.trunc(Number(countedStock));
    if (!Number.isFinite(parsed) || parsed < 0) {
      setReconcileError('Ingresa un peso físico válido mayor o igual a 0.');
      return;
    }

    setReconcileSubmitting(true);
    setReconcileError(null);
    try {
      await inventoryApi.reconcileIngredientStock(reconcileTarget.id, {
        counted_stock: parsed,
        notes: reconcileNotes.trim() || null,
      });
      setReconcileTarget(null);
      await onRefresh();
    } catch (err) {
      console.error('[TrackedIngredientsPanel] Failed to reconcile stock:', err);
      setReconcileError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo reconciliar el peso físico.',
      );
    } finally {
      setReconcileSubmitting(false);
    }
  };

  return (
    <Card
      title="Ingredientes rastreados (Queso y stock por peso/unidad)"
      description="Control en gramos enteros con soporte no bloqueante (puede bajar a negativo hasta reconciliar)."
    >
      {ingredients.length === 0 ? (
        <EmptyState
          title="Sin ingredientes rastreados"
          description="Activa el rastreo de stock en Ajustes > Catálogo e Ingredientes para verlos aquí."
        />
      ) : (
        <ul className="divide-y divide-border" aria-label="Ingredientes con control de stock">
          {ingredients.map((item) => {
            const unitLabel = item.stock_unit === 'GRAMS' ? 'g' : 'u.';
            const isNegative = item.current_stock < 0;
            const isLow = item.current_stock <= item.min_stock_alert;
            return (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-ink">{item.name}</span>
                    <Badge tone={isNegative ? 'danger' : isLow ? 'warning' : 'success'}>
                      <span className="tabular-nums">
                        {item.current_stock} {unitLabel}
                      </span>
                    </Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Alerta mínima:{' '}
                    <span className="tabular-nums">
                      {item.min_stock_alert} {unitLabel}
                    </span>
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => setMoldsTarget(item)}
                  >
                    <Weight className="h-3.5 w-3.5" aria-hidden="true" />
                    Ingresar moldes
                  </Button>
                  {canReconcile && (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => openReconcileModal(item)}
                    >
                      <Scale className="h-3.5 w-3.5" aria-hidden="true" />
                      Reconciliar peso físico
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <CheeseMoldsModal
        open={moldsTarget !== null}
        ingredient={moldsTarget}
        onClose={() => setMoldsTarget(null)}
        onSuccess={onRefresh}
      />

      <Modal
        open={reconcileTarget !== null}
        onClose={() => setReconcileTarget(null)}
        title={
          reconcileTarget
            ? `Reconciliar peso físico — ${reconcileTarget.name}`
            : 'Reconciliar peso físico'
        }
        description={
          reconcileTarget
            ? `Stock actual en sistema: ${reconcileTarget.current_stock} ${reconcileTarget.stock_unit === 'GRAMS' ? 'g' : 'u.'}`
            : undefined
        }
      >
        <form onSubmit={(e) => void handleReconcileSubmit(e)} className="space-y-3">
          <div>
            <label
              htmlFor="reconcile-counted"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Peso real en balanza (
              {reconcileTarget?.stock_unit === 'GRAMS' ? 'gramos' : 'unidades'})
            </label>
            <input
              id="reconcile-counted"
              type="number"
              min="0"
              step="1"
              value={countedStock}
              onChange={(e) => setCountedStock(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div>
            <label
              htmlFor="reconcile-notes"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Observación (opc.)
            </label>
            <input
              id="reconcile-notes"
              type="text"
              value={reconcileNotes}
              onChange={(e) => setReconcileNotes(e.target.value)}
              placeholder="Ej. Conteo físico al cierre"
              maxLength={500}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          {reconcileError && (
            <p role="alert" className="text-xs text-danger">
              {reconcileError}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setReconcileTarget(null)}
            >
              Cancelar
            </Button>
            <Button type="submit" loading={reconcileSubmitting}>
              Aplicar reconciliación
            </Button>
          </div>
        </form>
      </Modal>
    </Card>
  );
}
