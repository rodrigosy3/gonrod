import { Badge, Card, EmptyState, ErrorRetryState, LoadingState } from '../../components/ui';
import { useStoreStatus } from '../store-status/StoreStatusContext';

export interface ModulePlaceholderPageProps {
  title: string;
  description: string;
  handoffLabel: string;
}

export function ModulePlaceholderPage({
  title,
  description,
  handoffLabel,
}: ModulePlaceholderPageProps) {
  const { storeStatus, storeLoading, storeError, refreshStoreStatus } = useStoreStatus();

  return (
    <section aria-labelledby="module-page-heading" className="mx-auto max-w-4xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 id="module-page-heading" className="text-lg font-semibold text-ink">
            {title}
          </h1>
          <p className="text-sm text-ink-muted">{description}</p>
        </div>
        <Badge tone="neutral">{handoffLabel}</Badge>
      </div>

      {storeLoading && !storeStatus ? (
        <Card>
          <LoadingState label="Sincronizando contexto operativo..." />
        </Card>
      ) : storeError && !storeStatus ? (
        <ErrorRetryState
          title="No se pudo sincronizar la jornada actual"
          message={storeError}
          onRetry={() => void refreshStoreStatus()}
        />
      ) : !storeStatus ? (
        <EmptyState
          title="Sin estado de tienda disponible"
          description="Recarga esta sección para consultar la jornada actual."
        />
      ) : (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-ink-muted">Fecha operativa:</span>
            <strong className="font-semibold tabular-nums text-ink">
              {storeStatus.business_date}
            </strong>
            <Badge tone={storeStatus.is_open ? 'success' : 'neutral'}>
              {storeStatus.is_open ? 'Sesión abierta' : 'Sesión cerrada'}
            </Badge>
            {storeStatus.is_paused && <Badge tone="warning">Modo Pausa activo</Badge>}
          </div>
          <EmptyState
            title={`Módulo "${title}" listo para integración`}
            description={`La autenticación en memoria, el canal WebSocket por ticket y los permisos RBAC ya están activos. El flujo funcional de esta vista se implementa en ${handoffLabel}.`}
          />
        </Card>
      )}
    </section>
  );
}
