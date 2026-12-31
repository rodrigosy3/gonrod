import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { inventoryApi } from '../../api/inventoryApi';
import { resellablesApi } from '../../api/resellablesApi';
import type {
  InventorySummaryResponse,
  ResellableItemResponse,
  WasteLogResponse,
} from '../../api/types';
import { Button, ErrorRetryState, LoadingState } from '../../components/ui';
import { useRealtimeEvents } from '../../realtime/useRealtimeEvents';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from '../store-status/StoreStatusContext';
import { BoxStockPanel } from './BoxStockPanel';
import { DoughBatchesPanel } from './DoughBatchesPanel';
import { TrackedIngredientsPanel } from './TrackedIngredientsPanel';
import { WasteLogPanel } from './WasteLogPanel';

export function InventoryPage() {
  const { user } = useAuth();
  const { storeStatus, refreshInventorySummary } = useStoreStatus();

  const [summary, setSummary] = useState<InventorySummaryResponse | null>(null);
  const [resellables, setResellables] = useState<ResellableItemResponse[]>([]);
  const [wasteLogs, setWasteLogs] = useState<WasteLogResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const isManager = user?.role === 'OWNER' || user?.role === 'ADMIN';
  const defaultDate =
    storeStatus?.business_date ?? new Date().toISOString().slice(0, 10);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, resellablesRes, wasteRes] = await Promise.all([
        inventoryApi.getSummary(),
        resellablesApi.listResellables('AVAILABLE'),
        inventoryApi.listWasteLogs(),
      ]);
      setSummary(summaryRes);
      setResellables(resellablesRes);
      setWasteLogs(wasteRes);
    } catch (err) {
      console.error('[InventoryPage] Failed to load inventory data:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar el estado de inventario.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useRealtimeEvents(['stock.updated', 'resellable.updated'], () => {
    void loadAll();
  });

  const handleRefreshAll = async () => {
    await Promise.all([loadAll(), refreshInventorySummary()]);
  };

  if (loading && !summary) {
    return <LoadingState label="Cargando inventario y lotes FIFO..." />;
  }

  if (error && !summary) {
    return (
      <ErrorRetryState
        title="No se pudo cargar el inventario"
        message={error}
        onRetry={() => void loadAll()}
      />
    );
  }

  if (!summary) {
    return null;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-ink">Inventario FIFO, Queso y Mermas</h1>
          <p className="text-xs text-ink-muted">
            Operación no bloqueante sincronizada en tiempo real con el punto de venta.
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          loading={loading}
          onClick={() => void handleRefreshAll()}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Actualizar
        </Button>
      </div>

      <DoughBatchesPanel
        doughStocks={summary.dough_stocks}
        canExtendBatch={isManager}
        defaultProducedDate={defaultDate}
        onRefresh={handleRefreshAll}
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <BoxStockPanel boxStocks={summary.box_stocks} onRefresh={handleRefreshAll} />
        <TrackedIngredientsPanel
          ingredients={summary.tracked_ingredients}
          canReconcile={isManager}
          onRefresh={handleRefreshAll}
        />
      </div>

      <WasteLogPanel
        resellables={resellables}
        wasteLogs={wasteLogs}
        trackedIngredients={summary.tracked_ingredients}
        onRefresh={handleRefreshAll}
      />
    </div>
  );
}
