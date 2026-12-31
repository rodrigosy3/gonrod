import { AlertCircle, RefreshCw } from 'lucide-react';
import { Button } from './Button';

export interface ErrorRetryStateProps {
  title?: string;
  message?: string;
  onRetry: () => void;
  retryLabel?: string;
}

export function ErrorRetryState({
  title = 'No se pudo cargar esta sección',
  message = 'Ocurrió un problema al consultar el servidor. Verifica tu conexión e inténtalo de nuevo.',
  onRetry,
  retryLabel = 'Reintentar',
}: ErrorRetryStateProps) {
  return (
    <div
      role="alert"
      className="flex flex-col items-center justify-center gap-3 rounded-lg border border-danger/30 bg-danger-soft px-6 py-8 text-center"
    >
      <AlertCircle className="h-7 w-7 text-danger" aria-hidden="true" />
      <div>
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        <p className="mt-1 max-w-md text-sm text-ink-muted">{message}</p>
      </div>
      <Button variant="secondary" size="sm" onClick={onRetry}>
        <RefreshCw className="h-4 w-4" aria-hidden="true" />
        {retryLabel}
      </Button>
    </div>
  );
}
