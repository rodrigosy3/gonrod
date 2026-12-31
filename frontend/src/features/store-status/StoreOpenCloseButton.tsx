import { useState, type FormEvent } from 'react';
import { DoorClosed, DoorOpen, RefreshCw } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { Badge, Button, Modal } from '../../components/ui';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from './StoreStatusContext';

export function StoreOpenCloseButton() {
  const { hasRole } = useAuth();
  const { storeStatus, storeLoading, storeError, refreshStoreStatus, openStore, closeStore } =
    useStoreStatus();

  const canOperateStore = hasRole(['OWNER', 'ADMIN', 'CASHIER']);

  const [modalMode, setModalMode] = useState<'open' | 'close' | null>(null);
  const [openingCash, setOpeningCash] = useState('');
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  if (storeLoading && !storeStatus) {
    return (
      <Badge tone="neutral" role="status">
        Consultando tienda...
      </Badge>
    );
  }

  if (storeError && !storeStatus) {
    return (
      <Button
        variant="secondary"
        size="sm"
        onClick={() => void refreshStoreStatus()}
        title="Reintentar carga del estado de tienda"
      >
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        Reintentar estado
      </Button>
    );
  }

  if (!storeStatus) {
    return null;
  }

  // Read-only indicator for WAITER
  if (!canOperateStore) {
    return (
      <Badge
        tone={storeStatus.is_open ? 'success' : 'neutral'}
        role="status"
        aria-label={storeStatus.is_open ? 'Tienda abierta' : 'Tienda cerrada'}
      >
        <span
          aria-hidden="true"
          className={`h-2 w-2 rounded-full ${
            storeStatus.is_open ? 'bg-success' : 'bg-ink-muted'
          }`}
        />
        {storeStatus.is_open ? 'Tienda abierta' : 'Tienda cerrada'}
      </Badge>
    );
  }

  const openModalForAction = () => {
    setModalError(null);
    setNotes('');
    if (storeStatus.is_open) {
      setModalMode('close');
    } else {
      setOpeningCash(storeStatus.suggested_opening_cash);
      setModalMode('open');
    }
  };

  const handleOpenSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setModalError(null);
    const normalized = openingCash.trim();
    const numericCash = Number(normalized);
    if (!normalized || Number.isNaN(numericCash) || numericCash < 0) {
      setModalError('Ingresa un monto válido mayor o igual a S/ 0.00.');
      return;
    }

    setSubmitting(true);
    try {
      await openStore({
        opening_cash_amount: numericCash.toFixed(2),
        notes: notes.trim() || null,
      });
      setModalMode(null);
    } catch (err) {
      console.error('[StoreOpenCloseButton] Failed to open store session:', err);
      setModalError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo abrir la tienda. Intenta nuevamente.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleCloseSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setModalError(null);
    setSubmitting(true);
    try {
      await closeStore({
        notes: notes.trim() || null,
      });
      setModalMode(null);
    } catch (err) {
      console.error('[StoreOpenCloseButton] Failed to close store session:', err);
      setModalError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cerrar la tienda. Intenta nuevamente.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      {storeStatus.is_open ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={openModalForAction}
          aria-label="Cerrar tienda"
          className="border-success/40"
        >
          <span aria-hidden="true" className="h-2 w-2 rounded-full bg-success" />
          <DoorClosed className="h-4 w-4 text-ink-muted" aria-hidden="true" />
          <span>Cerrar tienda</span>
        </Button>
      ) : (
        <Button
          variant="primary"
          size="sm"
          onClick={openModalForAction}
          aria-label="Abrir tienda"
        >
          <DoorOpen className="h-4 w-4" aria-hidden="true" />
          <span>Abrir tienda</span>
        </Button>
      )}

      {/* Modal: Abrir tienda */}
      <Modal
        open={modalMode === 'open'}
        title="Abrir tienda"
        description={`Fecha operativa: ${storeStatus.business_date}`}
        onClose={() => {
          if (!submitting) {
            setModalMode(null);
          }
        }}
      >
        <form onSubmit={handleOpenSubmit} className="space-y-4" noValidate>
          {storeStatus.is_paused && (
            <div
              role="status"
              className="rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
            >
              La tienda está en Modo Pausa. Abrir sesión no bloquea el registro de pedidos internos.
            </div>
          )}

          {modalError && (
            <div
              role="alert"
              className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger"
            >
              {modalError}
            </div>
          )}

          <div>
            <label
              htmlFor="opening-cash-input"
              className="mb-1.5 block text-sm font-medium text-ink"
            >
              Fondo inicial de caja chica (S/)
            </label>
            <input
              id="opening-cash-input"
              name="opening_cash_amount"
              type="number"
              inputMode="decimal"
              min="0"
              step="0.10"
              required
              value={openingCash}
              onChange={(e) => setOpeningCash(e.target.value)}
              className="min-h-[44px] w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink focus:border-primary focus:outline-none lg:min-h-[40px]"
            />
            <p className="mt-1 text-xs text-ink-muted">
              Valor sugerido para hoy:{' '}
              <span className="font-medium tabular-nums">
                S/ {storeStatus.suggested_opening_cash}
              </span>
            </p>
          </div>

          <div>
            <label
              htmlFor="opening-notes-input"
              className="mb-1.5 block text-sm font-medium text-ink"
            >
              Notas de apertura (opcional)
            </label>
            <textarea
              id="opening-notes-input"
              name="notes"
              rows={2}
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Ej. Turno tarde completo"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={submitting}
              onClick={() => setModalMode(null)}
            >
              Cancelar
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={submitting}>
              Confirmar apertura
            </Button>
          </div>
        </form>
      </Modal>

      {/* Modal: Cerrar tienda */}
      <Modal
        open={modalMode === 'close'}
        title="Cerrar tienda"
        description="El cierre manual finaliza la sesión actual sin bloquear el acceso al POS."
        onClose={() => {
          if (!submitting) {
            setModalMode(null);
          }
        }}
      >
        <form onSubmit={handleCloseSubmit} className="space-y-4" noValidate>
          {modalError && (
            <div
              role="alert"
              className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger"
            >
              {modalError}
            </div>
          )}

          {storeStatus.active_session && (
            <div className="rounded-lg border border-border bg-surface-muted/60 px-3 py-2.5 text-sm">
              <p className="text-ink-muted">
                Fecha operativa:{' '}
                <strong className="font-medium tabular-nums text-ink">
                  {storeStatus.business_date}
                </strong>
              </p>
              <p className="mt-0.5 text-ink-muted">
                Caja chica registrada:{' '}
                <strong className="font-medium tabular-nums text-ink">
                  S/ {storeStatus.active_session.opening_cash_amount}
                </strong>
              </p>
            </div>
          )}

          <div>
            <label
              htmlFor="closing-notes-input"
              className="mb-1.5 block text-sm font-medium text-ink"
            >
              Notas de cierre (opcional)
            </label>
            <textarea
              id="closing-notes-input"
              name="notes"
              rows={2}
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Observaciones del cierre"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={submitting}
              onClick={() => setModalMode(null)}
            >
              Cancelar
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={submitting}>
              Confirmar cierre
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
}
