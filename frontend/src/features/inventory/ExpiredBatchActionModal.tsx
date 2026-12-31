import { useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import type {
  ActiveBatchSummary,
  DoughDiscardWasteType,
  SizeCode,
} from '../../api/types';
import { Button, Modal } from '../../components/ui';

export interface ExpiredBatchActionModalProps {
  open: boolean;
  mode: 'discard' | 'extend';
  batch: ActiveBatchSummary | null;
  sizeCode: SizeCode | null;
  onClose: () => void;
  onSuccess: () => Promise<void>;
}

const SIZE_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

export function ExpiredBatchActionModal({
  open,
  mode,
  batch,
  sizeCode,
  onClose,
  onSuccess,
}: ExpiredBatchActionModalProps) {
  const [newExpiresAt, setNewExpiresAt] = useState('');
  const [wasteType, setWasteType] = useState<DoughDiscardWasteType>('DOUGH_EXPIRED');
  const [reason, setReason] = useState('');
  const [estimatedCost, setEstimatedCost] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !batch) {
      return;
    }
    setReason('');
    setEstimatedCost('');
    setWasteType('DOUGH_EXPIRED');
    setError(null);

    // Suggest +1 day from current expiry
    const base = new Date(`${batch.expires_at}T00:00:00`);
    if (!Number.isNaN(base.getTime())) {
      base.setDate(base.getDate() + 1);
      setNewExpiresAt(base.toISOString().slice(0, 10));
    } else {
      setNewExpiresAt(batch.expires_at);
    }
  }, [open, batch, mode]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!batch) {
      return;
    }
    if (!reason.trim()) {
      setError('Ingresa el motivo de la acción.');
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      if (mode === 'extend') {
        if (!newExpiresAt) {
          setError('Selecciona la nueva fecha de vencimiento.');
          setSubmitting(false);
          return;
        }
        await inventoryApi.extendDoughBatch(batch.id, {
          new_expires_at: newExpiresAt,
          reason: reason.trim(),
        });
      } else {
        const parsedCost = estimatedCost.trim() !== '' ? Number(estimatedCost) : null;
        if (parsedCost !== null && (!Number.isFinite(parsedCost) || parsedCost < 0)) {
          setError('El costo estimado debe ser mayor o igual a 0.');
          setSubmitting(false);
          return;
        }
        await inventoryApi.discardDoughBatch(batch.id, {
          waste_type: wasteType,
          reason: reason.trim(),
          estimated_cost: parsedCost !== null ? parsedCost.toFixed(2) : null,
        });
      }
      await onSuccess();
      onClose();
    } catch (err) {
      console.error('[ExpiredBatchActionModal] Action failed:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo completar la acción sobre el lote.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={
        mode === 'extend'
          ? 'Conservar / Extender vencimiento de lote'
          : 'Descartar lote de masa por merma'
      }
      description={
        batch && sizeCode
          ? `Masa ${SIZE_LABELS[sizeCode]} · Restante: ${batch.remaining_qty} u. · Vence: ${batch.expires_at}`
          : undefined
      }
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
        {mode === 'extend' ? (
          <div>
            <label
              htmlFor="batch-new-expires"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Nueva fecha de vencimiento
            </label>
            <input
              id="batch-new-expires"
              type="date"
              value={newExpiresAt}
              onChange={(e) => setNewExpiresAt(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="batch-waste-type"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Tipo de merma
              </label>
              <select
                id="batch-waste-type"
                value={wasteType}
                onChange={(e) => setWasteType(e.target.value as DoughDiscardWasteType)}
                className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
              >
                <option value="DOUGH_EXPIRED">Masa vencida</option>
                <option value="DOUGH_DAMAGED">Masa dañada</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="batch-estimated-cost"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Costo estimado S/ (opc.)
              </label>
              <input
                id="batch-estimated-cost"
                type="number"
                step="0.01"
                min="0"
                value={estimatedCost}
                onChange={(e) => setEstimatedCost(e.target.value)}
                placeholder="0.00"
                className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
              />
            </div>
          </div>
        )}

        <div>
          <label htmlFor="batch-reason" className="mb-1 block text-xs font-medium text-ink">
            Motivo
          </label>
          <textarea
            id="batch-reason"
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={
              mode === 'extend'
                ? 'Ej. Fermentación en frío óptima, verificada visualmente'
                : 'Ej. Sobre-fermentación al cierre de jornada'
            }
            required
            maxLength={500}
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted"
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
          <Button
            type="submit"
            variant={mode === 'discard' ? 'danger' : 'primary'}
            loading={submitting}
          >
            {mode === 'extend' ? 'Extender fecha' : 'Confirmar descarte'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
