import { useState, type FormEvent } from 'react';
import { PauseCircle, PlayCircle } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { Badge, Button, Card } from '../../components/ui';
import { useStoreStatus } from '../store-status/StoreStatusContext';

export function StorePauseControl() {
  const { storeStatus, startPause, resumePause } = useStoreStatus();
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const isPaused = Boolean(storeStatus?.is_paused);

  const handleStartPause = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await startPause({ reason: reason.trim() || null });
      setReason('');
      setSuccessMsg('Modo Pausa activado. Los reportes programados quedan silenciados.');
    } catch (err) {
      console.error('[StorePauseControl] Failed to start pause:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo activar el Modo Pausa.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleResumePause = async () => {
    setSubmitting(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await resumePause();
      setSuccessMsg('Modo Pausa desactivado. La pizzería volvió a operación normal.');
    } catch (err) {
      console.error('[StorePauseControl] Failed to resume pause:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo reanudar la operación.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card
      title="Cerrado temporalmente (Modo Pausa)"
      description="Silencia reportes programados sin exigir fecha de fin. Útil para vacaciones, mantenimiento o cierre imprevisto."
      actions={
        <Badge tone={isPaused ? 'warning' : 'success'}>
          {isPaused ? 'En pausa' : 'Operación normal'}
        </Badge>
      }
    >
      {isPaused ? (
        <div className="space-y-3">
          <div className="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning">
            <p className="font-semibold">La tienda está actualmente en Modo Pausa.</p>
            {storeStatus?.active_pause?.reason && (
              <p className="mt-1">Motivo: {storeStatus.active_pause.reason}</p>
            )}
          </div>
          <Button
            variant="primary"
            size="sm"
            loading={submitting}
            onClick={() => void handleResumePause()}
          >
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
            Reanudar operación
          </Button>
        </div>
      ) : (
        <form onSubmit={(e) => void handleStartPause(e)} className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1">
            <label htmlFor="pause-reason" className="mb-1 block text-xs font-medium text-ink">
              Motivo de la pausa (opcional, sin fecha de fin)
            </label>
            <input
              id="pause-reason"
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Ej. Mantenimiento de horno / Feriado"
              maxLength={255}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>
          <Button type="submit" variant="secondary" size="sm" loading={submitting}>
            <PauseCircle className="h-4 w-4" aria-hidden="true" />
            Activar Modo Pausa
          </Button>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-2 text-xs text-danger">
          {error}
        </p>
      )}
      {successMsg && (
        <p role="status" className="mt-2 text-xs text-success">
          {successMsg}
        </p>
      )}
    </Card>
  );
}
