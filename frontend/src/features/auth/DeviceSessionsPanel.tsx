import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Laptop, RefreshCw, ShieldCheck, Smartphone, Trash2 } from 'lucide-react';
import { authApi } from '../../api/authApi';
import { ApiError } from '../../api/httpClient';
import type { SessionItemResponse } from '../../api/types';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
  Modal,
} from '../../components/ui';
import { useAuth } from './AuthContext';

function formatDateTimePe(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return new Intl.DateTimeFormat('es-PE', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function isMobileLabel(label: string): boolean {
  return /android|iphone|móvil|movil|celular|samsung/i.test(label);
}

export function DeviceSessionsPanel() {
  const { logout } = useAuth();
  const navigate = useNavigate();

  const [sessions, setSessions] = useState<SessionItemResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pendingRevoke, setPendingRevoke] = useState<SessionItemResponse | null>(null);
  const [revoking, setRevoking] = useState(false);

  const loadSessions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await authApi.listSessions();
      setSessions(items);
    } catch (err) {
      console.error('[DeviceSessionsPanel] Failed to fetch active sessions:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudieron consultar tus sesiones activas.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const handleConfirmRevoke = async () => {
    if (!pendingRevoke) {
      return;
    }
    setRevoking(true);
    setActionError(null);
    const target = pendingRevoke;
    try {
      await authApi.revokeSession(target.id);
      setPendingRevoke(null);
      if (target.is_current) {
        await logout();
        navigate('/login', { replace: true });
        return;
      }
      setSessions((prev) => prev.filter((item) => item.id !== target.id));
    } catch (err) {
      console.error('[DeviceSessionsPanel] Failed to revoke session:', err);
      setActionError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo revocar la sesión seleccionada.',
      );
    } finally {
      setRevoking(false);
    }
  };

  return (
    <section aria-labelledby="sessions-heading" className="mx-auto max-w-3xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 id="sessions-heading" className="text-lg font-semibold text-ink">
            Sesiones de mi cuenta
          </h1>
          <p className="text-sm text-ink-muted">
            Administra los dispositivos conectados con tu usuario y revoca el acceso en cualquier momento.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => void loadSessions()} disabled={loading}>
          <RefreshCw className="h-4 w-4" aria-hidden="true" />
          Actualizar
        </Button>
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2.5 text-sm text-danger"
        >
          {actionError}
        </div>
      )}

      {loading ? (
        <Card>
          <LoadingState label="Cargando sesiones activas..." />
        </Card>
      ) : error ? (
        <ErrorRetryState
          title="No se pudieron cargar tus sesiones"
          message={error}
          onRetry={() => void loadSessions()}
        />
      ) : sessions.length === 0 ? (
        <EmptyState
          title="Sin sesiones activas"
          description="No se encontraron sesiones registradas para esta cuenta."
          action={
            <Button variant="secondary" size="sm" onClick={() => void loadSessions()}>
              Volver a consultar
            </Button>
          }
        />
      ) : (
        <ul className="space-y-3" aria-label="Lista de dispositivos con sesión activa">
          {sessions.map((session) => {
            const DeviceIcon = isMobileLabel(session.device_label) ? Smartphone : Laptop;
            return (
              <li key={session.id}>
                <Card className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                  <div className="flex items-start gap-3">
                    <span
                      aria-hidden="true"
                      className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-surface-muted text-ink-muted"
                    >
                      <DeviceIcon className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-sm font-semibold text-ink">
                          {session.device_label}
                        </h2>
                        {session.is_current && (
                          <Badge tone="primary">
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            Sesión actual
                          </Badge>
                        )}
                      </div>
                      <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
                        <div>
                          <dt className="inline font-medium">IP: </dt>
                          <dd className="inline font-mono">
                            {session.ip_address ?? 'No registrada'}
                          </dd>
                        </div>
                        <div>
                          <dt className="inline font-medium">Inicio: </dt>
                          <dd className="inline tabular-nums">
                            {formatDateTimePe(session.created_at)}
                          </dd>
                        </div>
                        <div>
                          <dt className="inline font-medium">Expira: </dt>
                          <dd className="inline tabular-nums">
                            {formatDateTimePe(session.expires_at)}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  </div>

                  <Button
                    variant={session.is_current ? 'danger' : 'secondary'}
                    size="sm"
                    onClick={() => {
                      setActionError(null);
                      setPendingRevoke(session);
                    }}
                    className="shrink-0"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                    {session.is_current ? 'Cerrar esta sesión' : 'Revocar acceso'}
                  </Button>
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      <Modal
        open={pendingRevoke !== null}
        title="Revocar sesión de dispositivo"
        description={
          pendingRevoke?.is_current
            ? 'Al revocar tu sesión actual deberás iniciar sesión nuevamente en este dispositivo.'
            : `Se cerrará el acceso de "${pendingRevoke?.device_label ?? ''}" en cuanto expire su token activo o intente renovar sesión.`
        }
        onClose={() => {
          if (!revoking) {
            setPendingRevoke(null);
          }
        }}
        footer={
          <>
            <Button
              variant="secondary"
              size="sm"
              disabled={revoking}
              onClick={() => setPendingRevoke(null)}
            >
              Cancelar
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={revoking}
              onClick={() => void handleConfirmRevoke()}
            >
              Confirmar revocación
            </Button>
          </>
        }
      >
        <p className="text-sm text-ink-muted">
          Dispositivo seleccionado:{' '}
          <strong className="font-medium text-ink">{pendingRevoke?.device_label}</strong>
        </p>
      </Modal>
    </section>
  );
}
