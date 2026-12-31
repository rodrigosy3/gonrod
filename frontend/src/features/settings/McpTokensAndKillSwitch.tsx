import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Copy, KeyRound, ShieldAlert, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { mcpTokensApi } from '../../api/mcpTokensApi';
import { storeApi } from '../../api/storeApi';
import type {
  McpTokenCreatedResponse,
  McpTokenItemResponse,
  UserResponse,
} from '../../api/types';
import { usersApi } from '../../api/usersApi';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
  Modal,
} from '../../components/ui';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from '../store-status/StoreStatusContext';

export function McpTokensAndKillSwitch() {
  const { user } = useAuth();
  const { refreshStoreStatus } = useStoreStatus();
  const isOwner = user?.role === 'OWNER';

  const [mcpEnabled, setMcpEnabled] = useState(true);
  const [tokens, setTokens] = useState<McpTokenItemResponse[]>([]);
  const [users, setUsers] = useState<UserResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [togglingKillSwitch, setTogglingKillSwitch] = useState(false);

  // Create PAT form
  const [label, setLabel] = useState('');
  const [expiresInDays, setExpiresInDays] = useState('');
  const [targetUserId, setTargetUserId] = useState('');
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  // One-time reveal dialog for plain_token
  const [createdToken, setCreatedToken] = useState<McpTokenCreatedResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [settingsRes, tokensRes, usersRes] = await Promise.all([
        storeApi.getSettings(),
        mcpTokensApi.listTokens(),
        isOwner ? usersApi.listUsers() : Promise.resolve<UserResponse[]>([]),
      ]);
      setMcpEnabled(settingsRes.mcp_enabled);
      setTokens(tokensRes);
      setUsers(usersRes);
    } catch (err) {
      console.error('[McpTokensAndKillSwitch] Failed to load MCP security settings:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar la configuración de acceso MCP.',
      );
    } finally {
      setLoading(false);
    }
  }, [isOwner]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleToggleKillSwitch = async () => {
    if (!isOwner) {
      return;
    }
    setTogglingKillSwitch(true);
    setActionError(null);
    try {
      const next = !mcpEnabled;
      const updated = await storeApi.updateSettings({ mcp_enabled: next });
      setMcpEnabled(updated.mcp_enabled);
      await refreshStoreStatus();
    } catch (err) {
      console.error('[McpTokensAndKillSwitch] Failed to toggle mcp_enabled:', err);
      setActionError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cambiar el estado del servidor MCP.',
      );
    } finally {
      setTogglingKillSwitch(false);
    }
  };

  const handleCreateToken = async (event: FormEvent) => {
    event.preventDefault();
    if (!label.trim()) {
      setActionError('Ingresa una etiqueta para identificar el token.');
      return;
    }

    const parsedDays =
      expiresInDays.trim() !== '' ? Math.trunc(Number(expiresInDays)) : null;
    if (parsedDays !== null && (!Number.isFinite(parsedDays) || parsedDays < 1 || parsedDays > 3650)) {
      setActionError('Los días de expiración deben estar entre 1 y 3650.');
      return;
    }

    setCreating(true);
    setActionError(null);
    try {
      const created = await mcpTokensApi.createToken({
        label: label.trim(),
        expires_in_days: parsedDays,
        user_id: isOwner && targetUserId ? targetUserId : null,
      });
      setCreatedToken(created);
      setCopied(false);
      setLabel('');
      setExpiresInDays('');
      setTargetUserId('');
      await loadData();
    } catch (err) {
      console.error('[McpTokensAndKillSwitch] Failed to create PAT:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo emitir el token PAT.',
      );
    } finally {
      setCreating(false);
    }
  };

  const handleRevokeToken = async (tokenId: string) => {
    setRevokingId(tokenId);
    setActionError(null);
    try {
      await mcpTokensApi.revokeToken(tokenId);
      await loadData();
    } catch (err) {
      console.error('[McpTokensAndKillSwitch] Failed to revoke PAT:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo revocar el token.',
      );
    } finally {
      setRevokingId(null);
    }
  };

  const handleCopyPlainToken = async () => {
    if (!createdToken) {
      return;
    }
    try {
      await navigator.clipboard.writeText(createdToken.plain_token);
      setCopied(true);
    } catch (err) {
      console.error('[McpTokensAndKillSwitch] Clipboard copy failed:', err);
    }
  };

  const closeRevealModal = () => {
    setCreatedToken(null);
    setCopied(false);
  };

  if (loading) {
    return <LoadingState label="Cargando seguridad MCP y tokens PAT..." />;
  }

  if (error) {
    return (
      <ErrorRetryState
        title="Error al cargar seguridad MCP"
        message={error}
        onRetry={() => void loadData()}
      />
    );
  }

  const delegableUsers = users.filter(
    (u) => u.is_active && u.role !== 'CUSTOMER' && u.id !== user?.id,
  );

  return (
    <div className="space-y-4">
      {actionError && (
        <p
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {actionError}
        </p>
      )}

      {/* Global Kill Switch */}
      <Card
        title="Interruptor global del servidor MCP (Kill Switch)"
        description="Bloquea inmediatamente todas las llamadas al endpoint /mcp si se desactiva."
        actions={
          <Badge tone={mcpEnabled ? 'success' : 'danger'}>
            {mcpEnabled ? 'MCP Habilitado' : 'MCP Bloqueado'}
          </Badge>
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2 text-xs text-ink-muted">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            <span>
              {isOwner
                ? 'Solo el OWNER puede conmutar este interruptor de emergencia.'
                : 'Solo lectura para ADMIN. Contacta al OWNER para habilitar o bloquear /mcp.'}
            </span>
          </div>

          <button
            type="button"
            role="switch"
            aria-checked={mcpEnabled}
            aria-label="Habilitar servidor MCP"
            disabled={!isOwner || togglingKillSwitch}
            onClick={() => void handleToggleKillSwitch()}
            className={`inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 lg:h-9 ${
              mcpEnabled
                ? 'border-success/40 bg-success-soft text-success'
                : 'border-danger/40 bg-danger-soft text-danger'
            }`}
          >
            <span>{mcpEnabled ? 'Activo (Desactivar)' : 'Desactivado (Activar)'}</span>
          </button>
        </div>
      </Card>

      {/* PATs creation & list */}
      <Card
        title="Tokens de acceso personal (PATs MCP)"
        description="Credenciales opacas para conectar clientes IA al servidor gonrod-mcp."
      >
        <form onSubmit={(e) => void handleCreateToken(e)} className="grid gap-3 sm:grid-cols-12">
          <div className={isOwner ? 'sm:col-span-5' : 'sm:col-span-6'}>
            <label htmlFor="pat-label" className="mb-1 block text-xs font-medium text-ink">
              Etiqueta del token
            </label>
            <input
              id="pat-label"
              type="text"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="Ej. Claude Desktop Laptop"
              maxLength={100}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className={isOwner ? 'sm:col-span-2' : 'sm:col-span-3'}>
            <label htmlFor="pat-days" className="mb-1 block text-xs font-medium text-ink">
              Expira en (días)
            </label>
            <input
              id="pat-days"
              type="number"
              min="1"
              max="3650"
              value={expiresInDays}
              onChange={(e) => setExpiresInDays(e.target.value)}
              placeholder="Sin vencimiento"
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          {isOwner && (
            <div className="sm:col-span-3">
              <label htmlFor="pat-user" className="mb-1 block text-xs font-medium text-ink">
                Cuenta destino
              </label>
              <select
                id="pat-user"
                value={targetUserId}
                onChange={(e) => setTargetUserId(e.target.value)}
                className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
              >
                <option value="">Mi cuenta ({user?.username})</option>
                {delegableUsers.map((u) => (
                  <option key={u.id} value={u.id}>
                    @{u.username} ({u.role})
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className={`flex items-end ${isOwner ? 'sm:col-span-2' : 'sm:col-span-3'}`}>
            <Button type="submit" size="sm" loading={creating} className="w-full">
              <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
              Crear PAT
            </Button>
          </div>
        </form>

        <div className="mt-4 border-t border-border pt-3">
          {tokens.length === 0 ? (
            <EmptyState
              title="Sin tokens PAT emitidos"
              description="Crea un token para autorizar un asistente MCP."
            />
          ) : (
            <ul className="divide-y divide-border" aria-label="Listado de tokens PAT">
              {tokens.map((tok) => {
                const isRevoked = tok.revoked_at !== null;
                return (
                  <li
                    key={tok.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-ink">{tok.label}</span>
                        <code className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-xs text-ink">
                          {tok.token_prefix}
                        </code>
                        <Badge tone={isRevoked ? 'neutral' : 'success'}>
                          {isRevoked ? 'Revocado' : 'Activo'}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-xs tabular-nums text-ink-muted">
                        Último uso:{' '}
                        {tok.last_used_at
                          ? new Date(tok.last_used_at).toLocaleString('es-PE')
                          : 'Nunca'}
                        {tok.expires_at
                          ? ` · Vence: ${new Date(tok.expires_at).toLocaleDateString('es-PE')}`
                          : ' · Sin vencimiento'}
                      </p>
                    </div>

                    {!isRevoked && (
                      <Button
                        size="sm"
                        variant="danger"
                        loading={revokingId === tok.id}
                        disabled={revokingId !== null}
                        onClick={() => void handleRevokeToken(tok.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        Revocar
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </Card>

      {/* One-time plain_token reveal modal */}
      <Modal
        open={createdToken !== null}
        onClose={closeRevealModal}
        title="Token PAT generado (única visualización)"
        description="Copia y guarda este token ahora. Por seguridad, no volverá a mostrarse al cerrar esta ventana."
      >
        {createdToken && (
          <div className="space-y-3">
            <div className="rounded-lg border border-warning/40 bg-warning-soft p-3 text-xs text-warning">
              <strong>Advertencia:</strong> este valor secreto se muestra una sola vez. Si lo
              pierdes deberás revocarlo y emitir uno nuevo.
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-border bg-surface-muted p-2.5">
              <code
                data-testid="pat-plain-token"
                className="min-w-0 flex-1 break-all font-mono text-xs font-semibold text-ink"
              >
                {createdToken.plain_token}
              </code>
              <Button size="sm" variant="secondary" onClick={() => void handleCopyPlainToken()}>
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                {copied ? 'Copiado' : 'Copiar'}
              </Button>
            </div>

            <div className="flex justify-end pt-2">
              <Button variant="primary" onClick={closeRevealModal}>
                Entendido, ya lo guardé
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
