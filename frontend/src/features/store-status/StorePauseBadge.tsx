import { PauseCircle } from 'lucide-react';
import { Badge } from '../../components/ui';
import { useStoreStatus } from './StoreStatusContext';

export function StorePauseBadge() {
  const { storeStatus } = useStoreStatus();

  if (!storeStatus?.is_paused) {
    return null;
  }

  const reason = storeStatus.active_pause?.reason;

  return (
    <Badge
      tone="warning"
      role="status"
      aria-live="polite"
      title={reason ? `Motivo: ${reason}` : 'Tienda en Modo Pausa'}
    >
      <PauseCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>Cerrado temporalmente (Modo Pausa)</span>
    </Badge>
  );
}
