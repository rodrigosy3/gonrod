import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { Button } from './Button';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

// Global UI exception boundary (AGENTS.md Sec. 6)
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  override componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error('[ErrorBoundary] Unhandled UI render exception:', error, errorInfo.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false });
  };

  override render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-canvas p-6">
          <div
            role="alert"
            className="w-full max-w-md rounded-xl border border-danger/30 bg-surface p-6 text-center"
          >
            <AlertTriangle className="mx-auto h-9 w-9 text-danger" aria-hidden="true" />
            <h1 className="mt-3 text-lg font-semibold text-ink">
              Ocurrió un error inesperado en la interfaz
            </h1>
            <p className="mt-1 text-sm text-ink-muted">
              El incidente quedó registrado en consola. Puedes reintentar o recargar la aplicación.
            </p>
            <div className="mt-5 flex items-center justify-center gap-2">
              <Button variant="primary" onClick={this.handleReset}>
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                Reintentar
              </Button>
              <Button variant="secondary" onClick={() => window.location.reload()}>
                Recargar página
              </Button>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
