import { useState, type FormEvent } from 'react';
import { AlertTriangle, CalendarClock, PlusCircle, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import type {
  ActiveBatchSummary,
  DoughStockSummary,
  SizeCode,
} from '../../api/types';
import { Badge, Button, Card, EmptyState } from '../../components/ui';
import { ExpiredBatchActionModal } from './ExpiredBatchActionModal';

export interface DoughBatchesPanelProps {
  doughStocks: DoughStockSummary[];
  canExtendBatch: boolean;
  defaultProducedDate: string;
  onRefresh: () => Promise<void>;
}

const SIZE_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

export function DoughBatchesPanel({
  doughStocks,
  canExtendBatch,
  defaultProducedDate,
  onRefresh,
}: DoughBatchesPanelProps) {
  const [sizeCode, setSizeCode] = useState<SizeCode>('FAMILIAR');
  const [producedDate, setProducedDate] = useState(defaultProducedDate);
  const [initialQty, setInitialQty] = useState('12');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [modalState, setModalState] = useState<{
    open: boolean;
    mode: 'discard' | 'extend';
    batch: ActiveBatchSummary | null;
    sizeCode: SizeCode | null;
  }>({ open: false, mode: 'discard', batch: null, sizeCode: null });

  const selectedStock = doughStocks.find((s) => s.size_code === sizeCode);
  const currentDeficit = selectedStock && selectedStock.current_stock < 0
    ? Math.abs(selectedStock.current_stock)
    : 0;
  const parsedQty = Number(initialQty);
  const absorbedByDeficit =
    currentDeficit > 0 && Number.isFinite(parsedQty) && parsedQty > 0
      ? Math.min(currentDeficit, Math.floor(parsedQty))
      : 0;

  const handleRegisterBatch = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const qty = Math.floor(Number(initialQty));
    if (!Number.isFinite(qty) || qty <= 0) {
      setError('Ingresa una cantidad entera mayor a 0.');
      return;
    }

    setSubmitting(true);
    try {
      await inventoryApi.registerDoughBatch({
        size_code: sizeCode,
        produced_date: producedDate,
        initial_qty: qty,
      });
      await onRefresh();
    } catch (err) {
      console.error('[DoughBatchesPanel] Failed to register dough batch:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo registrar la tanda de masas.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card
      title="Masas FIFO por tamaño"
      description="Control no bloqueante por lotes. Las ventas descuentan automáticamente del lote más antiguo."
    >
      {/* Quick new dough batch form */}
      <form
        onSubmit={(e) => void handleRegisterBatch(e)}
        className="mb-4 grid gap-3 rounded-lg border border-border bg-surface-muted/50 p-3 sm:grid-cols-12"
      >
        <div className="sm:col-span-3">
          <label htmlFor="dough-size" className="mb-1 block text-xs font-medium text-ink">
            Tamaño
          </label>
          <select
            id="dough-size"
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
          <label htmlFor="dough-date" className="mb-1 block text-xs font-medium text-ink">
            Fecha de producción
          </label>
          <input
            id="dough-date"
            type="date"
            value={producedDate}
            onChange={(e) => setProducedDate(e.target.value)}
            required
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
          />
        </div>

        <div className="sm:col-span-2">
          <label htmlFor="dough-qty" className="mb-1 block text-xs font-medium text-ink">
            Cantidad (u.)
          </label>
          <input
            id="dough-qty"
            type="number"
            min="1"
            step="1"
            value={initialQty}
            onChange={(e) => setInitialQty(e.target.value)}
            required
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
          />
        </div>

        <div className="flex items-end sm:col-span-3">
          <Button type="submit" size="sm" loading={submitting} className="w-full">
            <PlusCircle className="h-4 w-4" aria-hidden="true" />
            Ingresar tanda
          </Button>
        </div>

        {currentDeficit > 0 && (
          <p
            role="status"
            className="rounded-md border border-warning/30 bg-warning-soft px-2.5 py-1.5 text-xs text-warning sm:col-span-12"
          >
            Stock negativo detectado en <strong>{SIZE_LABELS[sizeCode]}</strong> (déficit de{' '}
            <strong className="tabular-nums">{currentDeficit}</strong> u.):{' '}
            <strong className="tabular-nums">{absorbedByDeficit}</strong> unidad(es) de esta tanda
            absorberán el déficit pendiente automáticamente.
          </p>
        )}

        {error && (
          <p role="alert" className="text-xs text-danger sm:col-span-12">
            {error}
          </p>
        )}
      </form>

      {/* Stocks & FIFO active batches */}
      {doughStocks.length === 0 ? (
        <EmptyState
          title="Sin registros de masas"
          description="No se encontraron configuraciones de stock de masas."
        />
      ) : (
        <div className="grid gap-3 lg:grid-cols-3">
          {doughStocks.map((stock) => {
            const isNegative = stock.current_stock < 0;
            const isLow = stock.current_stock <= stock.min_stock_alert;
            return (
              <div
                key={stock.id}
                className="rounded-lg border border-border bg-surface p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink">
                    {SIZE_LABELS[stock.size_code]}
                  </h3>
                  <Badge
                    tone={isNegative ? 'danger' : isLow ? 'warning' : 'success'}
                  >
                    <span className="tabular-nums">{stock.current_stock} u.</span>
                  </Badge>
                </div>
                <p className="mt-0.5 text-xs text-ink-muted">
                  Alerta mínima: <span className="tabular-nums">{stock.min_stock_alert}</span> u.
                </p>

                <div className="mt-3 space-y-2">
                  {stock.active_batches.length === 0 ? (
                    <p className="text-xs italic text-ink-muted">
                      Sin lotes activos en cámara.
                    </p>
                  ) : (
                    stock.active_batches.map((batch) => (
                      <div
                        key={batch.id}
                        className={`rounded-lg border p-2.5 text-xs ${
                          batch.is_expired_pending_review
                            ? 'border-danger/40 bg-danger-soft/60'
                            : 'border-border bg-surface-muted/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-medium tabular-nums text-ink">
                            Prod: {batch.produced_date}
                          </span>
                          <span className="font-semibold tabular-nums text-ink">
                            {batch.remaining_qty}/{batch.initial_qty} u.
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center justify-between gap-1 text-ink-muted">
                          <span className="tabular-nums">Vence: {batch.expires_at}</span>
                          {batch.is_expired_pending_review && (
                            <span className="inline-flex items-center gap-1 font-semibold text-danger">
                              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                              Vencido
                            </span>
                          )}
                        </div>

                        <div className="mt-2 flex flex-wrap gap-1.5">
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() =>
                              setModalState({
                                open: true,
                                mode: 'discard',
                                batch,
                                sizeCode: stock.size_code,
                              })
                            }
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                            Descartar por merma
                          </Button>
                          {canExtendBatch && batch.is_expired_pending_review && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() =>
                                setModalState({
                                  open: true,
                                  mode: 'extend',
                                  batch,
                                  sizeCode: stock.size_code,
                                })
                              }
                            >
                              <CalendarClock className="h-3 w-3" aria-hidden="true" />
                              Conservar / Extender fecha
                            </Button>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <ExpiredBatchActionModal
        open={modalState.open}
        mode={modalState.mode}
        batch={modalState.batch}
        sizeCode={modalState.sizeCode}
        onClose={() => setModalState((prev) => ({ ...prev, open: false }))}
        onSuccess={onRefresh}
      />
    </Card>
  );
}
