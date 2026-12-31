import type { ButtonHTMLAttributes, ReactNode } from 'react';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success';
export type ButtonSize = 'sm' | 'md';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  children: ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    'bg-primary text-white border-transparent hover:bg-primary-hover disabled:opacity-55',
  secondary:
    'bg-surface text-ink border-border hover:bg-surface-muted disabled:opacity-55',
  ghost:
    'bg-transparent text-ink-muted border-transparent hover:bg-surface-muted hover:text-ink disabled:opacity-50',
  danger:
    'bg-danger text-white border-transparent hover:opacity-90 disabled:opacity-55',
  success:
    'bg-success text-white border-transparent hover:opacity-90 disabled:opacity-55',
};

// Compacta operativa: 36-40px en escritorio, minimo 44px tactil en movil
const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'min-h-[44px] lg:min-h-[36px] px-3 text-sm',
  md: 'min-h-[44px] lg:min-h-[40px] px-4 text-sm',
};

export function Button({
  variant = 'primary',
  size = 'md',
  loading = false,
  disabled,
  className = '',
  type = 'button',
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`inline-flex items-center justify-center gap-2 rounded-lg border font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...rest}
    >
      {loading && (
        <span
          aria-hidden="true"
          className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
        />
      )}
      {children}
    </button>
  );
}
