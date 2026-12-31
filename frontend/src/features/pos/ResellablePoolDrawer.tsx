import { useState } from 'react';
import { Flame, Snowflake, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { resellablesApi } from '../../api/resellablesApi';
import type { ResellableItemResponse } from '../../api/types';
import {
  Badge,
  Button,
  EmptyState,
  ErrorRetryState,
  LoadingState,
  Modal,
} from '../../components/ui';
import { PREP_STATE_UI_LABELS, SIZE_FULL_LABELS } from './posTypes';

export interface ResellablePoolDrawerProps {
  open: boolean;
  items: ResellableItemResponse[];
  loading: boolean;
  error: string | null;
  selectedResellableIdsInCart: ReadonlySet<string>;
  canDiscard: boolean;
  onClose: () => void;
  onRefresh: () => void;
  onAddResellable: (item: ResellableItemResponse) => void;
}

export function ResellablePoolDrawer({
  open,
  items,
  loading,
  error,
  selectedResellableIdsInCart,
  canDiscard,
  onClose,
  onRefresh,
  onAddResellable,
}: ResellablePoolDrawerProps) {
  const [discardTargetId, setDiscardTargetId] = useState<string | null>(null);
  const [discardReason, setDiscardReason] = useState('');
  const [discardSubmitting, setDiscardSubmitting] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);

  const handleConfirmDiscard = async (resellableId: string) => {
    const cleaned = discardReason.trim();
    if (!cleaned) {
      setDiscardError('Ingresa un motivo para registrar el descarte como merma.');
      return;
    }
    setDiscardSubmitting(true);
    setDiscardError(null);
    try {
      await resellablesApi.discardResellable(resellableId, { reason: cleaned });
      setDiscardTargetId(null);
      setDiscardReason('');
      onRefresh();
    } catch (err) {
      console.error('[ResellablePoolDrawer] Failed to discard resellable item:', err);
      setDiscardError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo descartar la pizza del pool.',
      );
    } finally {
      setDiscardSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title="Pool de pizzas revendibles"
      description="Cada fila representa 1 pizza física disponible. Al revenderla se bloquea en cantidad 1 sin descontar masa ni queso base nuevamente."
      onClose={onClose}
      footer={
        <Button variant="secondary" size="sm" onClick={onClose}>
          Cerrar
        </Button>
      }
    >
      {loading && items.length === 0 ? (
        <LoadingState compact label="Consultando pool revendible..." />
      ) : error ? (
        <ErrorRetryState
          title="Error al cargar el pool revendible"
          message={error}
          onRetry={onRefresh}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Sin pizzas disponibles en el pool"
          description="Cuando una anulación libere una pizza física al pool aparecerá aquí."
        />
      ) : (
        <div className="max-h-96 space-y-2.5 overflow-y-auto pr-0.5">
          {discardError && (
            <div
              role="alert"
              className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              {discardError}
            </div>
          )}

          {items.map((item) => {
            const alreadyInCart = selectedResellableIdsInCart.has(item.id);
            const isDiscarding = discardTargetId === item.id;

            return (
              <div
                key={item.id}
                className="rounded-lg border border-border bg-surface-muted/40 p-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-ink">
                      {item.item_description_snapshot}
                    </p>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      <Badge tone="neutral">{SIZE_FULL_LABELS[item.size_code]}</Badge>
                      <Badge tone={item.prep_state === 'BAKED' ? 'warning' : 'primary'}>
                        {item.prep_state === 'BAKED' ? (
                          <Flame className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Snowflake className="h-3 w-3" aria-hidden="true" />
                        )}
                        {PREP_STATE_UI_LABELS[item.prep_state]}
                      </Badge>
                      <span className="text-xs font-bold tabular-nums text-ink">
                        S/ {item.suggested_price}
                      </span>
                    </div>
                  </div>
                </div>

                {isDiscarding ? (
                  <div className="mt-2.5 space-y-2 border-t border-border pt-2.5">
                    <label
                      htmlFor={`discard-reason-${item.id}`}
                      className="block text-xs font-medium text-ink"
                    >
                      Motivo del descarte (se registra en mermas)
                    </label>
                    <input
                      id={`discard-reason-${item.id}`}
                      type="text"
                      value={discardReason}
                      onChange={(e) => setDiscardReason(e.target.value)}
                      placeholder="Ej. Enfriada fuera de estándar"
                      className="min-h-[38px] w-full rounded-lg border border-border bg-surface px-2.5 text-xs text-ink focus:border-primary focus:outline-none"
                    />
                    <div className="flex justify-end gap-2">
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={discardSubmitting}
                        onClick={() => {
                          setDiscardTargetId(null);
                          setDiscardReason('');
                        }}
                      >
                        Cancelar
                      </Button>
                      <Button
                        variant="danger"
                        size="sm"
                        loading={discardSubmitting}
                        onClick={() => void handleConfirmDiscard(item.id)}
                      >
                        Confirmar merma
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2.5 flex flex-wrap items-center justify-end gap-2">
                    {canDiscard && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setDiscardError(null);
                          setDiscardTargetId(item.id);
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-danger" aria-hidden="true" />
                        Descartar
                      </Button>
                    )}
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={alreadyInCart}
                      onClick={() => {
                        onAddResellable(item);
                        onClose();
                      }}
                    >
                      {alreadyInCart ? 'Ya en el pedido' : 'Añadir (1 u.)'}
                    </Button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Modal>
  );
}
