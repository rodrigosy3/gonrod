import { useMemo, useState } from 'react';
import { ArrowRightLeft, CheckCircle2, Search } from 'lucide-react';
import type {
  PendingYapePaymentItem,
  ReclassifiableCashPaymentItem,
} from '../../api/types';
import { Badge, Button, Card, EmptyState } from '../../components/ui';

export interface PendingYapeListProps {
  pendingYape: PendingYapePaymentItem[];
  reclassifiableCash: ReclassifiableCashPaymentItem[];
  busyPaymentId: string | null;
  onVerifyOrReclassify: (paymentId: string) => Promise<void>;
}

function formatHour(isoDate: string): string {
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) {
    return isoDate;
  }
  return parsed.toLocaleTimeString('es-PE', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

export function PendingYapeList({
  pendingYape,
  reclassifiableCash,
  busyPaymentId,
  onVerifyOrReclassify,
}: PendingYapeListProps) {
  const [amountQuery, setAmountQuery] = useState('');

  const filteredCash = useMemo(() => {
    const clean = amountQuery.trim();
    if (!clean) {
      return reclassifiableCash;
    }
    const normalized = clean.replace(',', '.');
    return reclassifiableCash.filter(
      (item) =>
        item.amount.includes(normalized) ||
        String(item.order_number).includes(normalized) ||
        item.items.some((line) => line.toLowerCase().includes(normalized.toLowerCase())),
    );
  }, [reclassifiableCash, amountQuery]);

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {/* Yapes pendientes de verificación */}
      <Card
        title="Yapes pendientes de verificación"
        description="Confirma el abono real en tu app Yape para cerrar el cuadre."
        actions={
          <Badge tone={pendingYape.length > 0 ? 'yape' : 'success'}>
            {pendingYape.length} pendiente{pendingYape.length === 1 ? '' : 's'}
          </Badge>
        }
      >
        {pendingYape.length === 0 ? (
          <EmptyState
            title="Sin Yapes pendientes"
            description="Todos los cobros por Yape registrados hoy ya fueron verificados."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Pagos Yape pendientes">
            {pendingYape.map((item) => (
              <li
                key={item.payment_id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-ink">
                      #{item.order_number}
                    </span>
                    <span className="text-xs tabular-nums text-ink-muted">
                      {formatHour(item.created_at)}
                    </span>
                    <span className="text-sm font-semibold tabular-nums text-yape">
                      S/ {item.amount}
                    </span>
                  </div>
                  {item.items.length > 0 && (
                    <p className="truncate text-xs text-ink-muted">
                      {item.items.join(' · ')}
                    </p>
                  )}
                </div>

                <Button
                  size="sm"
                  variant="primary"
                  loading={busyPaymentId === item.payment_id}
                  disabled={busyPaymentId !== null}
                  onClick={() => void onVerifyOrReclassify(item.payment_id)}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Verificar Yape
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {/* Reclasificación rápida Efectivo -> Yape verificado */}
      <Card
        title="Reclasificar Efectivo a Yape"
        description="Busca por monto o #ticket un cobro registrado por error como efectivo."
      >
        <div className="mb-3">
          <label htmlFor="reclassify-cash-search" className="sr-only">
            Buscar pago en efectivo por monto o ticket
          </label>
          <div className="relative">
            <Search
              className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-ink-muted"
              aria-hidden="true"
            />
            <input
              id="reclassify-cash-search"
              type="text"
              value={amountQuery}
              onChange={(event) => setAmountQuery(event.target.value)}
              placeholder="Buscar por monto (ej. 30.00) o #ticket"
              className="h-10 w-full rounded-lg border border-border bg-surface pl-9 pr-3 text-sm text-ink placeholder:text-ink-muted lg:h-9"
            />
          </div>
        </div>

        {filteredCash.length === 0 ? (
          <EmptyState
            title="Sin pagos en efectivo coincidentes"
            description="No hay cobros en efectivo activos que coincidan con el filtro."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Pagos en efectivo reclasificables">
            {filteredCash.map((item) => (
              <li
                key={item.payment_id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-ink">
                      #{item.order_number}
                    </span>
                    <span className="text-xs tabular-nums text-ink-muted">
                      {formatHour(item.created_at)}
                    </span>
                    <span className="text-sm font-semibold tabular-nums text-ink">
                      S/ {item.amount}
                    </span>
                  </div>
                  {item.items.length > 0 && (
                    <p className="truncate text-xs text-ink-muted">
                      {item.items.join(' · ')}
                    </p>
                  )}
                </div>

                <Button
                  size="sm"
                  variant="secondary"
                  loading={busyPaymentId === item.payment_id}
                  disabled={busyPaymentId !== null}
                  onClick={() => void onVerifyOrReclassify(item.payment_id)}
                >
                  <ArrowRightLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Pasar a Yape verificado
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
