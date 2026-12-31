import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import type { TrackedIngredientSummary } from '../../api/types';
import { Button, Modal } from '../../components/ui';

export interface CheeseMoldsModalProps {
  open: boolean;
  ingredient: TrackedIngredientSummary | null;
  onClose: () => void;
  onSuccess: () => Promise<void>;
}

export function CheeseMoldsModal({
  open,
  ingredient,
  onClose,
  onSuccess,
}: CheeseMoldsModalProps) {
  const [weights, setWeights] = useState<string[]>(['1200']);
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setWeights(['1200']);
      setNotes('');
      setError(null);
    }
  }, [open]);

  const parsedWeights = useMemo(
    () => weights.map((w) => Math.trunc(Number(w))),
    [weights],
  );

  const totalGrams = useMemo(
    () => parsedWeights.reduce((acc, val) => (Number.isFinite(val) && val > 0 ? acc + val : acc), 0),
    [parsedWeights],
  );

  const handleAddRow = () => {
    setWeights((prev) => [...prev, '']);
  };

  const handleRemoveRow = (index: number) => {
    setWeights((prev) => (prev.length > 1 ? prev.filter((_, idx) => idx !== index) : prev));
  };

  const handleChangeRow = (index: number, value: string) => {
    setWeights((prev) => prev.map((item, idx) => (idx === index ? value : item)));
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!ingredient) {
      return;
    }

    if (parsedWeights.length === 0 || parsedWeights.some((val) => !Number.isFinite(val) || val <= 0)) {
      setError('Cada molde debe tener un peso entero mayor a 0 gramos.');
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await inventoryApi.registerIngredientMolds(ingredient.id, {
        mold_weights_grams: parsedWeights,
        notes: notes.trim() || null,
      });
      await onSuccess();
      onClose();
    } catch (err) {
      console.error('[CheeseMoldsModal] Failed to register molds:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo registrar el ingreso de moldes.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={ingredient ? `Ingresar moldes — ${ingredient.name}` : 'Ingresar moldes'}
      description="Registra el peso individual en gramos de cada molde. Se sumarán automáticamente al stock."
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
        <div className="space-y-2">
          {weights.map((weight, index) => (
            <div key={index} className="flex items-center gap-2">
              <label
                htmlFor={`mold-weight-${index}`}
                className="w-20 shrink-0 text-xs font-medium text-ink-muted"
              >
                Molde #{index + 1}
              </label>
              <input
                id={`mold-weight-${index}`}
                type="number"
                min="1"
                step="1"
                value={weight}
                onChange={(e) => handleChangeRow(index, e.target.value)}
                placeholder="Ej. 1190"
                required
                className="h-11 flex-1 rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
              />
              <span className="text-xs text-ink-muted">g</span>
              {weights.length > 1 && (
                <button
                  type="button"
                  onClick={() => handleRemoveRow(index)}
                  aria-label={`Quitar molde ${index + 1}`}
                  className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-surface-muted hover:text-danger"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              )}
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between rounded-lg border border-border bg-surface-muted/50 px-3 py-2">
          <Button type="button" size="sm" variant="ghost" onClick={handleAddRow}>
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Añadir otro molde
          </Button>
          <p className="text-sm font-semibold tabular-nums text-ink">
            Total a ingresar: <span data-testid="molds-total-grams">{totalGrams}</span> g
          </p>
        </div>

        <div>
          <label htmlFor="molds-notes" className="mb-1 block text-xs font-medium text-ink">
            Nota / proveedor (opc.)
          </label>
          <input
            id="molds-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Ej. Lote quesería local"
            maxLength={500}
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
          />
        </div>

        {error && (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" loading={submitting}>
            Guardar {weights.length} molde{weights.length === 1 ? '' : 's'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
