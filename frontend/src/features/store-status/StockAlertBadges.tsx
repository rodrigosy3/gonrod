import { Link } from 'react-router-dom';
import { AlertTriangle, ClockAlert, PackageMinus } from 'lucide-react';
import { Badge } from '../../components/ui';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from './StoreStatusContext';

export function StockAlertBadges() {
  const { hasRole } = useAuth();
  const { inventorySummary } = useStoreStatus();

  if (!inventorySummary) {
    return null;
  }

  const { has_negative_stock, has_expired_dough_batches, has_low_stock } =
    inventorySummary.badges;

  if (!has_negative_stock && !has_expired_dough_batches && !has_low_stock) {
    return null;
  }

  const canOpenInventory = hasRole(['OWNER', 'ADMIN', 'CASHIER']);

  const content = (
    <div
      className="flex flex-wrap items-center gap-1.5"
      role="status"
      aria-live="polite"
      aria-label="Indicadores de stock en vivo"
    >
      {has_negative_stock && (
        <Badge tone="danger">
          <PackageMinus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Stock negativo</span>
        </Badge>
      )}
      {has_expired_dough_batches && (
        <Badge tone="warning">
          <ClockAlert className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Masas vencidas</span>
        </Badge>
      )}
      {has_low_stock && (
        <Badge tone="warning">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Stock bajo</span>
        </Badge>
      )}
    </div>
  );

  if (canOpenInventory) {
    return (
      <Link
        to="/inventory"
        className="rounded-md focus-visible:outline-2 focus-visible:outline-offset-2"
        title="Ir a Inventario y Mermas"
      >
        {content}
      </Link>
    );
  }

  return content;
}
