import type { ReactNode } from 'react';
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import type { StaffRole } from '../../api/types';
import { Button, Card, LoadingState } from '../../components/ui';
import { useAuth } from './AuthContext';

export interface RequireRoleProps {
  allowedRoles?: readonly StaffRole[];
  children?: ReactNode;
}

export function RequireRole({ allowedRoles, children }: RequireRoleProps) {
  const { status, user, hasRole } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  if (status === 'bootstrapping') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas p-4">
        <LoadingState label="Verificando sesión..." />
      </div>
    );
  }

  if (status !== 'authenticated' || !user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (allowedRoles && allowedRoles.length > 0 && !hasRole(allowedRoles)) {
    return (
      <div className="mx-auto max-w-lg py-8">
        <Card className="text-center">
          <ShieldAlert className="mx-auto h-9 w-9 text-warning" aria-hidden="true" />
          <h2 className="mt-3 text-base font-semibold text-ink">Acceso restringido</h2>
          <p className="mt-1 text-sm text-ink-muted">
            Tu rol actual no tiene permisos para acceder a esta sección.
          </p>
          <div className="mt-4 flex justify-center">
            <Button variant="primary" size="sm" onClick={() => navigate('/pos', { replace: true })}>
              Ir a Pedidos / POS
            </Button>
          </div>
        </Card>
      </div>
    );
  }

  return children ? <>{children}</> : <Outlet />;
}
