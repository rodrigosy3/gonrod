import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Eye, EyeOff, Lock, LogIn, Monitor, User } from 'lucide-react';
import { ApiError, isMockModeEnabled } from '../../api/httpClient';
import { Badge, Button, Card, LoadingState, ThemeToggle } from '../../components/ui';
import { useAuth } from './AuthContext';

function detectDefaultDeviceLabel(): string {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent : '';
  if (/Android/i.test(ua)) {
    return 'Android — Navegador PWA';
  }
  if (/Windows/i.test(ua)) {
    return 'Windows — Navegador PWA';
  }
  return 'Navegador PWA';
}

interface LocationState {
  from?: { pathname?: string };
}

export function LoginPage() {
  const { status, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectPath = (location.state as LocationState | null)?.from?.pathname || '/pos';

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [deviceLabel, setDeviceLabel] = useState(detectDefaultDeviceLabel);
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (status === 'bootstrapping') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas p-4">
        <LoadingState label="Restaurando sesión..." />
      </div>
    );
  }

  if (status === 'authenticated') {
    return <Navigate to={redirectPath === '/login' ? '/pos' : redirectPath} replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrorMessage(null);

    const trimmedUser = username.trim();
    const trimmedDevice = deviceLabel.trim() || 'Navegador PWA';
    if (!trimmedUser || !password) {
      setErrorMessage('Ingresa tu usuario y contraseña para continuar.');
      return;
    }

    setSubmitting(true);
    try {
      await login({
        username: trimmedUser,
        password,
        device_label: trimmedDevice,
      });
      navigate(redirectPath === '/login' ? '/pos' : redirectPath, { replace: true });
    } catch (err) {
      console.error('[LoginPage] Authentication failed:', err);
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setErrorMessage('Usuario o contraseña incorrectos.');
        } else if (err.status === 403) {
          setErrorMessage(err.message || 'No tienes permisos para acceder a esta aplicación.');
        } else {
          setErrorMessage(err.message || 'No se pudo iniciar sesión. Intenta nuevamente.');
        }
      } else {
        setErrorMessage('Error inesperado al iniciar sesión. Intenta nuevamente.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="flex items-center justify-between px-4 py-3 sm:px-6">
        <div className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-sm font-bold text-white"
          >
            G
          </span>
          <span className="text-sm font-semibold tracking-tight text-ink">gonrod</span>
        </div>
        <ThemeToggle compact />
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-6">
        <Card className="w-full max-w-sm p-6">
          <div className="mb-5">
            <h1 className="text-xl font-semibold tracking-tight text-ink">Iniciar sesión</h1>
            <p className="mt-1 text-sm text-ink-muted">
              Accede al sistema operativo de pizzería gonrod.
            </p>
            {isMockModeEnabled() && (
              <div className="mt-3">
                <Badge tone="warning">Modo simulación activo (VITE_USE_MOCKS=true)</Badge>
              </div>
            )}
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="mb-4 rounded-lg border border-danger/30 bg-danger-soft px-3 py-2.5 text-sm text-danger"
            >
              {errorMessage}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <div>
              <label
                htmlFor="login-username"
                className="mb-1.5 block text-sm font-medium text-ink"
              >
                Usuario
              </label>
              <div className="relative">
                <User
                  className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-ink-muted"
                  aria-hidden="true"
                />
                <input
                  id="login-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="ej. owner"
                  className="min-h-[44px] w-full rounded-lg border border-border bg-surface pr-3 pl-9 text-sm text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none lg:min-h-[40px]"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="mb-1.5 block text-sm font-medium text-ink"
              >
                Contraseña
              </label>
              <div className="relative">
                <Lock
                  className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-ink-muted"
                  aria-hidden="true"
                />
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="min-h-[44px] w-full rounded-lg border border-border bg-surface pr-11 pl-9 text-sm text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none lg:min-h-[40px]"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
                  className="absolute top-1/2 right-1.5 inline-flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-ink"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
            </div>

            <div>
              <label
                htmlFor="login-device"
                className="mb-1.5 block text-sm font-medium text-ink"
              >
                Etiqueta de dispositivo
              </label>
              <div className="relative">
                <Monitor
                  className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-ink-muted"
                  aria-hidden="true"
                />
                <input
                  id="login-device"
                  name="device_label"
                  type="text"
                  maxLength={150}
                  value={deviceLabel}
                  onChange={(e) => setDeviceLabel(e.target.value)}
                  placeholder="Laptop Caja / Celular Mozo"
                  className="min-h-[44px] w-full rounded-lg border border-border bg-surface pr-3 pl-9 text-sm text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none lg:min-h-[40px]"
                />
              </div>
              <p className="mt-1 text-xs text-ink-muted">
                Ayuda a identificar este dispositivo en &laquo;Sesiones de mi cuenta&raquo;.
              </p>
            </div>

            <Button type="submit" variant="primary" loading={submitting} className="w-full">
              <LogIn className="h-4 w-4" aria-hidden="true" />
              {submitting ? 'Ingresando...' : 'Ingresar'}
            </Button>
          </form>
        </Card>
      </main>
    </div>
  );
}
