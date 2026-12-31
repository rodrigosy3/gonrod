export interface LoadingStateProps {
  label?: string;
  compact?: boolean;
}

export function LoadingState({ label = 'Cargando información...', compact = false }: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center gap-3 text-center text-ink-muted ${
        compact ? 'py-6' : 'py-12'
      }`}
    >
      <span
        aria-hidden="true"
        className="h-6 w-6 animate-spin rounded-full border-2 border-primary border-t-transparent"
      />
      <p className="text-sm font-medium text-ink-muted">{label}</p>
    </div>
  );
}
