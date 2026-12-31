import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ChevronLeft, ChevronRight, Search } from 'lucide-react';
import { auditApi } from '../../api/auditApi';
import { ApiError } from '../../api/httpClient';
import type { AuditLogListResponse } from '../../api/types';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
} from '../../components/ui';

const PAGE_SIZE = 25;

export function AuditLogsViewer() {
  const [actionFilter, setActionFilter] = useState('');
  const [appliedAction, setAppliedAction] = useState('');
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<AuditLogListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await auditApi.listAuditLogs({
        limit: PAGE_SIZE,
        offset,
        action: appliedAction || undefined,
      });
      setData(res);
    } catch (err) {
      console.error('[AuditLogsViewer] Failed to load audit logs:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar la bitácora de auditoría.',
      );
    } finally {
      setLoading(false);
    }
  }, [offset, appliedAction]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const handleFilterSubmit = (event: FormEvent) => {
    event.preventDefault();
    setOffset(0);
    setAppliedAction(actionFilter.trim());
  };

  const total = data?.total ?? 0;
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_SIZE < total;

  return (
    <Card
      title="Bitácora de auditoría (solo lectura)"
      description="Registro inmutable de acciones ejecutadas desde PWA, servidor MCP y tareas del sistema."
    >
      <form onSubmit={handleFilterSubmit} className="mb-3 flex flex-wrap gap-2">
        <div className="relative min-w-[220px] flex-1">
          <label htmlFor="audit-action-filter" className="sr-only">
            Filtrar por código de acción
          </label>
          <Search
            className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-ink-muted"
            aria-hidden="true"
          />
          <input
            id="audit-action-filter"
            type="text"
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="Filtrar por acción (ej. STORE_SESSION_OPENED)"
            className="h-10 w-full rounded-lg border border-border bg-surface pl-9 pr-3 text-sm text-ink lg:h-9"
          />
        </div>
        <Button type="submit" size="sm" variant="secondary">
          Filtrar
        </Button>
      </form>

      {loading && !data ? (
        <LoadingState label="Cargando bitácora de auditoría..." />
      ) : error && !data ? (
        <ErrorRetryState
          title="No se pudo cargar la auditoría"
          message={error}
          onRetry={() => void loadLogs()}
        />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="Sin eventos de auditoría"
          description="No se encontraron registros para el filtro actual."
        />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-ink-muted">
                  <th className="py-2 pr-3 font-semibold">Fecha / Hora</th>
                  <th className="py-2 px-2 font-semibold">Actor</th>
                  <th className="py-2 px-2 font-semibold">Canal</th>
                  <th className="py-2 px-2 font-semibold">Acción</th>
                  <th className="py-2 pl-2 font-semibold">Entidad / Detalle</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.items.map((item) => (
                  <tr key={item.id}>
                    <td className="py-2 pr-3 whitespace-nowrap tabular-nums text-ink-muted">
                      {new Date(item.created_at).toLocaleString('es-PE')}
                    </td>
                    <td className="py-2 px-2">
                      <span className="font-medium text-ink">@{item.actor_username}</span>{' '}
                      <span className="text-ink-muted">({item.actor_role})</span>
                    </td>
                    <td className="py-2 px-2">
                      <Badge
                        tone={
                          item.source_channel === 'MCP'
                            ? 'yape'
                            : item.source_channel === 'SYSTEM'
                              ? 'warning'
                              : 'neutral'
                        }
                      >
                        {item.source_channel}
                      </Badge>
                    </td>
                    <td className="py-2 px-2 font-mono font-semibold text-ink">
                      {item.action}
                    </td>
                    <td className="py-2 pl-2 text-ink-muted">
                      <span className="font-mono">{item.entity_type}</span>:{' '}
                      <span className="font-mono text-[11px]">{item.entity_id}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-center justify-between border-t border-border pt-3 text-xs text-ink-muted">
            <span className="tabular-nums">
              Mostrando {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} de {total}
            </span>
            <div className="flex gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                disabled={!hasPrev || loading}
                onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                Anterior
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={!hasNext || loading}
                onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              >
                Siguiente
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>
          </div>
        </>
      )}
    </Card>
  );
}
