import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Pencil, Trash2, UserPlus } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import type { StaffRole, UserResponse } from '../../api/types';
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
import { ROLE_LABELS } from '../store-status/navigation';

const OWNER_ASSIGNABLE_ROLES: StaffRole[] = ['OWNER', 'ADMIN', 'CASHIER', 'WAITER'];
const ADMIN_ASSIGNABLE_ROLES: StaffRole[] = ['CASHIER', 'WAITER'];

export function UsersRbacAdmin() {
  const { user: currentUser } = useAuth();
  const isOwner = currentUser?.role === 'OWNER';
  const assignableRoles = isOwner ? OWNER_ASSIGNABLE_ROLES : ADMIN_ASSIGNABLE_ROLES;

  const [users, setUsers] = useState<UserResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Create form
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<StaffRole>('CASHIER');
  const [creating, setCreating] = useState(false);

  // Edit modal
  const [editTarget, setEditTarget] = useState<UserResponse | null>(null);
  const [editFullName, setEditFullName] = useState('');
  const [editRole, setEditRole] = useState<StaffRole>('CASHIER');
  const [editPassword, setEditPassword] = useState('');
  const [editActive, setEditActive] = useState(true);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await usersApi.listUsers();
      setUsers(data);
    } catch (err) {
      console.error('[UsersRbacAdmin] Failed to list users:', err);
      setError(
        err instanceof ApiError ? err.message : 'No se pudo cargar el listado de usuarios.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUsers();
  }, [loadUsers]);

  const activeOwnersCount = users.filter((u) => u.role === 'OWNER' && u.is_active).length;

  const canEditRow = (row: UserResponse): boolean => {
    if (isOwner) {
      return true;
    }
    return row.role !== 'OWNER' && row.role !== 'ADMIN';
  };

  const handleCreateUser = async (event: FormEvent) => {
    event.preventDefault();
    setActionError(null);
    if (!username.trim() || !fullName.trim() || password.length < 8) {
      setActionError('Completa usuario, nombre completo y contraseña (mínimo 8 caracteres).');
      return;
    }

    setCreating(true);
    try {
      await usersApi.createUser({
        username: username.trim(),
        full_name: fullName.trim(),
        password,
        role,
      });
      setUsername('');
      setFullName('');
      setPassword('');
      setRole('CASHIER');
      await loadUsers();
    } catch (err) {
      console.error('[UsersRbacAdmin] Failed to create user:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo crear el usuario.',
      );
    } finally {
      setCreating(false);
    }
  };

  const openEditModal = (row: UserResponse) => {
    setEditTarget(row);
    setEditFullName(row.full_name);
    setEditRole(
      (assignableRoles.includes(row.role as StaffRole)
        ? row.role
        : assignableRoles[0]) as StaffRole,
    );
    setEditPassword('');
    setEditActive(row.is_active);
    setEditError(null);
  };

  const handleSaveEdit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editTarget) {
      return;
    }
    if (editPassword.length > 0 && editPassword.length < 8) {
      setEditError('La nueva contraseña debe tener al menos 8 caracteres.');
      return;
    }

    setSavingEdit(true);
    setEditError(null);
    try {
      await usersApi.updateUser(editTarget.id, {
        full_name: editFullName.trim(),
        role: editRole,
        is_active: editActive,
        password: editPassword.length >= 8 ? editPassword : null,
      });
      setEditTarget(null);
      await loadUsers();
    } catch (err) {
      console.error('[UsersRbacAdmin] Failed to update user:', err);
      setEditError(
        err instanceof ApiError ? err.message : 'No se pudo actualizar el usuario.',
      );
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDeleteUser = async (row: UserResponse) => {
    if (!isOwner) {
      return;
    }
    setDeletingId(row.id);
    setActionError(null);
    try {
      await usersApi.deleteUser(row.id);
      await loadUsers();
    } catch (err) {
      console.error('[UsersRbacAdmin] Failed to delete user:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo eliminar el usuario.',
      );
    } finally {
      setDeletingId(null);
    }
  };

  if (loading && users.length === 0) {
    return <LoadingState label="Cargando usuarios y roles RBAC..." />;
  }

  if (error && users.length === 0) {
    return (
      <ErrorRetryState
        title="Error al cargar usuarios"
        message={error}
        onRetry={() => void loadUsers()}
      />
    );
  }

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

      {/* Create user form */}
      <Card
        title="Crear cuenta de personal"
        description={
          isOwner
            ? 'Como OWNER puedes crear cuentas con cualquier rol operativo o administrativo.'
            : 'Como ADMIN solo puedes crear cuentas con rol Cajero o Mesero.'
        }
      >
        <form onSubmit={(e) => void handleCreateUser(e)} className="grid gap-3 sm:grid-cols-12">
          <div className="sm:col-span-3">
            <label htmlFor="usr-username" className="mb-1 block text-xs font-medium text-ink">
              Usuario
            </label>
            <input
              id="usr-username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="ej. cajero2"
              minLength={2}
              maxLength={50}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="usr-fullname" className="mb-1 block text-xs font-medium text-ink">
              Nombre completo
            </label>
            <input
              id="usr-fullname"
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Ej. Ana Pérez"
              maxLength={120}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="usr-role" className="mb-1 block text-xs font-medium text-ink">
              Rol
            </label>
            <select
              id="usr-role"
              value={role}
              onChange={(e) => setRole(e.target.value as StaffRole)}
              className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
            >
              {assignableRoles.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABELS[r]} ({r})
                </option>
              ))}
            </select>
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="usr-password" className="mb-1 block text-xs font-medium text-ink">
              Contraseña (8+)
            </label>
            <input
              id="usr-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={8}
              maxLength={128}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="flex items-end sm:col-span-2">
            <Button type="submit" size="sm" loading={creating} className="w-full">
              <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
              Crear
            </Button>
          </div>
        </form>
      </Card>

      {/* Users table */}
      <Card title="Cuentas registradas">
        {users.length === 0 ? (
          <EmptyState
            title="Sin usuarios"
            description="No hay cuentas registradas."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Listado de usuarios RBAC">
            {users.map((row) => {
              const isSelfLastOwner =
                isOwner &&
                row.id === currentUser?.id &&
                row.role === 'OWNER' &&
                activeOwnersCount <= 1;

              return (
                <li
                  key={row.id}
                  data-testid={`user-row-${row.username}`}
                  className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-ink">{row.full_name}</span>
                      <span className="font-mono text-xs text-ink-muted">@{row.username}</span>
                      <Badge tone={row.role === 'OWNER' ? 'primary' : 'neutral'}>
                        {row.role}
                      </Badge>
                      <Badge tone={row.is_active ? 'success' : 'danger'}>
                        {row.is_active ? 'Activo' : 'Inactivo'}
                      </Badge>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {canEditRow(row) && (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => openEditModal(row)}
                      >
                        <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                        Editar
                      </Button>
                    )}

                    {/* Strictly hidden for ADMIN; disabled for last active OWNER self */}
                    {isOwner && (
                      <Button
                        size="sm"
                        variant="danger"
                        disabled={isSelfLastOwner || deletingId !== null}
                        loading={deletingId === row.id}
                        title={
                          isSelfLastOwner
                            ? 'No puedes eliminar al único OWNER activo del sistema'
                            : 'Eliminar usuario'
                        }
                        onClick={() => void handleDeleteUser(row)}
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        Eliminar
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      {/* Edit user modal */}
      <Modal
        open={editTarget !== null}
        onClose={() => setEditTarget(null)}
        title={editTarget ? `Editar usuario @${editTarget.username}` : 'Editar usuario'}
      >
        <form onSubmit={(e) => void handleSaveEdit(e)} className="space-y-3">
          <div>
            <label htmlFor="edit-usr-name" className="mb-1 block text-xs font-medium text-ink">
              Nombre completo
            </label>
            <input
              id="edit-usr-name"
              type="text"
              value={editFullName}
              onChange={(e) => setEditFullName(e.target.value)}
              required
              maxLength={120}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div>
            <label htmlFor="edit-usr-role" className="mb-1 block text-xs font-medium text-ink">
              Rol
            </label>
            <select
              id="edit-usr-role"
              value={editRole}
              onChange={(e) => setEditRole(e.target.value as StaffRole)}
              className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
            >
              {assignableRoles.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABELS[r]} ({r})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="edit-usr-pass" className="mb-1 block text-xs font-medium text-ink">
              Nueva contraseña (opcional, 8+ caracteres)
            </label>
            <input
              id="edit-usr-pass"
              type="password"
              value={editPassword}
              onChange={(e) => setEditPassword(e.target.value)}
              placeholder="Dejar vacío para mantener"
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <label className="inline-flex items-center gap-2 text-sm text-ink">
            <input
              type="checkbox"
              checked={editActive}
              onChange={(e) => setEditActive(e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            Cuenta activa
          </label>

          {editError && (
            <p role="alert" className="text-xs text-danger">
              {editError}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={() => setEditTarget(null)}>
              Cancelar
            </Button>
            <Button type="submit" loading={savingEdit}>
              Guardar cambios
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
