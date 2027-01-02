import { useEffect, useMemo, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Wifi,
  WifiOff,
  X,
} from 'lucide-react';
import { Badge, Button, ThemeToggle } from '../../components/ui';
import { useRealtimeStatus } from '../../realtime/useRealtimeEvents';
import { isStaffRole, useAuth } from '../auth/AuthContext';
import { getNavigationForRole, ROLE_LABELS, type NavItemConfig } from './navigation';
import { StockAlertBadges } from './StockAlertBadges';
import { StoreOpenCloseButton } from './StoreOpenCloseButton';
import { StorePauseBadge } from './StorePauseBadge';
import { useStoreStatus } from './StoreStatusContext';

export function AppShell() {
  const { user, logout } = useAuth();
  const { storeStatus, storeError, inventorySummary, refreshStoreStatus } = useStoreStatus();
  const wsStatus = useRealtimeStatus();
  const location = useLocation();
  const navigate = useNavigate();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);

  const navItems = useMemo<NavItemConfig[]>(() => {
    if (!user || !isStaffRole(user.role)) {
      return [];
    }
    return getNavigationForRole(user.role);
  }, [user]);

  const hasAnyStockBadge = Boolean(
    inventorySummary?.badges.has_negative_stock ||
      inventorySummary?.badges.has_expired_dough_batches ||
      inventorySummary?.badges.has_low_stock,
  );

  // Close mobile "Más" drawer on route navigation or Escape key
  useEffect(() => {
    setMobileDrawerOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!mobileDrawerOpen) {
      return;
    }
    const handleEsc = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileDrawerOpen(false);
      }
    };
    document.addEventListener('keydown', handleEsc);
    return () => document.removeEventListener('keydown', handleEsc);
  }, [mobileDrawerOpen]);

  const currentNav = navItems.find((item) => location.pathname.startsWith(item.path));
  const mobilePrimaryItems = navItems.slice(0, 3);
  const mobileSecondaryItems = navItems.slice(3);

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  const wsBadge =
    wsStatus === 'connected' ? (
      <Badge tone="success" title="Sincronización en tiempo real activa">
        <Wifi className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">En vivo</span>
      </Badge>
    ) : wsStatus === 'reconnecting' || wsStatus === 'connecting' ? (
      <Badge tone="warning" title="Reconectando canal en tiempo real">
        <Wifi className="h-3.5 w-3.5 animate-pulse" aria-hidden="true" />
        <span className="hidden sm:inline">Reconectando</span>
      </Badge>
    ) : (
      <Badge tone="neutral" title="Sin conexión en tiempo real">
        <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">Sin conexión</span>
      </Badge>
    );

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      {/* Desktop Collapsible Sidebar (>= 1024px) */}
      <aside
        aria-label="Navegación principal"
        className={`no-print hidden shrink-0 border-r border-border bg-surface transition-[width] duration-150 lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:self-start ${
          sidebarCollapsed ? 'w-[68px]' : 'w-[240px]'
        }`}
      >
        <div
          className={`shrink-0 border-b border-border ${
            sidebarCollapsed
              ? 'flex flex-col items-center justify-center gap-1.5 px-2 py-2'
              : 'flex h-14 items-center justify-between px-3'
          }`}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden="true"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-sm font-bold text-white"
            >
              G
            </span>
            {!sidebarCollapsed && (
              <span className="truncate text-sm font-semibold tracking-tight text-ink">
                gonrod
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => setSidebarCollapsed((prev) => !prev)}
            aria-expanded={!sidebarCollapsed}
            aria-label={sidebarCollapsed ? 'Expandir menú lateral' : 'Contraer menú lateral'}
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-ink-muted hover:bg-surface-muted hover:text-ink"
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        <nav className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2" aria-label="Secciones disponibles">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.id}
                to={item.path}
                title={sidebarCollapsed ? item.label : undefined}
                className={({ isActive }) =>
                  `relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm font-medium transition-colors ${
                    isActive
                      ? 'bg-primary-soft text-primary-ink'
                      : 'text-ink-muted hover:bg-surface-muted hover:text-ink'
                  } ${sidebarCollapsed ? 'justify-center px-0' : ''}`
                }
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                {item.showStockIndicator && hasAnyStockBadge && (
                  <span
                    aria-label="Alerta de stock activa"
                    className={`h-2 w-2 rounded-full ${
                      inventorySummary?.badges.has_negative_stock ? 'bg-danger' : 'bg-warning'
                    } ${sidebarCollapsed ? 'absolute top-1.5 right-2' : 'ml-auto shrink-0'}`}
                  />
                )}
              </NavLink>
            );
          })}
        </nav>

        <div className="shrink-0 border-t border-border p-2.5">
          {!sidebarCollapsed && user && isStaffRole(user.role) && (
            <div className="mb-2 px-1">
              <p className="truncate text-sm font-medium text-ink">{user.full_name}</p>
              <p className="truncate text-xs text-ink-muted">
                @{user.username} · {ROLE_LABELS[user.role]}
              </p>
            </div>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void handleLogout()}
            aria-label="Cerrar sesión"
            title={sidebarCollapsed ? 'Cerrar sesión' : undefined}
            className={`w-full ${sidebarCollapsed ? 'px-0' : 'justify-start'}`}
          >
            <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
            {!sidebarCollapsed && <span>Cerrar sesión</span>}
          </Button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Compact Top Header */}
        <header className="no-print sticky top-0 z-30 border-b border-border bg-surface/95 backdrop-blur">
          <div className="flex min-h-14 flex-wrap items-center justify-between gap-2 px-3 py-2 sm:px-5">
            <div className="flex min-w-0 items-center gap-2.5">
              <span
                aria-hidden="true"
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-sm font-bold text-white lg:hidden"
              >
                G
              </span>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-ink">
                  {currentNav?.label ?? 'gonrod'}
                </p>
                {storeStatus && (
                  <p className="text-xs tabular-nums text-ink-muted">
                    Jornada: {storeStatus.business_date}
                  </p>
                )}
              </div>
              {wsBadge}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <StorePauseBadge />
              <StockAlertBadges />
              <StoreOpenCloseButton />
              <ThemeToggle />
            </div>
          </div>

          {storeError && storeStatus && (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 border-t border-danger/20 bg-danger-soft px-4 py-1.5 text-xs text-danger"
            >
              <span>No se pudo sincronizar el estado de tienda: {storeError}</span>
              <button
                type="button"
                onClick={() => void refreshStoreStatus()}
                className="inline-flex items-center gap-1 font-medium underline"
              >
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                Reintentar
              </button>
            </div>
          )}
        </header>

        {/* Active View */}
        <main className="flex-1 px-3 py-4 pb-20 sm:px-5 lg:pb-6">
          <Outlet />
        </main>
      </div>

      {/* Mobile Fixed Bottom Navigation (< 1024px) */}
      <nav
        aria-label="Navegación móvil"
        className="no-print fixed inset-x-0 bottom-0 z-40 border-t border-border bg-surface lg:hidden"
      >
        <div className="grid h-14 grid-cols-4">
          {mobilePrimaryItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.id}
                to={item.path}
                className={({ isActive }) =>
                  `flex min-h-[44px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition-colors ${
                    isActive ? 'text-primary-ink' : 'text-ink-muted'
                  }`
                }
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                <span className="truncate">{item.shortLabel}</span>
              </NavLink>
            );
          })}

          <button
            type="button"
            onClick={() => setMobileDrawerOpen(true)}
            aria-expanded={mobileDrawerOpen}
            aria-controls="mobile-more-drawer"
            className={`relative flex min-h-[44px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
              mobileDrawerOpen ? 'text-primary-ink' : 'text-ink-muted'
            }`}
          >
            <Menu className="h-4 w-4" aria-hidden="true" />
            <span>Más</span>
            {hasAnyStockBadge && mobileSecondaryItems.some((i) => i.showStockIndicator) && (
              <span
                aria-hidden="true"
                className={`absolute top-2 right-6 h-2 w-2 rounded-full ${
                  inventorySummary?.badges.has_negative_stock ? 'bg-danger' : 'bg-warning'
                }`}
              />
            )}
          </button>
        </div>
      </nav>

      {/* Mobile "Más" Accessible Drawer */}
      {mobileDrawerOpen && (
        <div
          className="no-print fixed inset-0 z-50 flex items-end bg-black/50 lg:hidden"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setMobileDrawerOpen(false);
            }
          }}
        >
          <div
            id="mobile-more-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Más opciones de navegación"
            className="w-full rounded-t-xl border-t border-border bg-surface p-4"
          >
            <div className="mb-3 flex items-center justify-between">
              <div>
                <p className="text-sm font-semibold text-ink">{user?.full_name}</p>
                {user && isStaffRole(user.role) && (
                  <p className="text-xs text-ink-muted">
                    @{user.username} · {ROLE_LABELS[user.role]}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setMobileDrawerOpen(false)}
                aria-label="Cerrar menú móvil"
                className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-ink-muted hover:bg-surface-muted hover:text-ink"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-1">
              {mobileSecondaryItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.id}
                    to={item.path}
                    className={({ isActive }) =>
                      `flex min-h-[44px] items-center gap-3 rounded-lg px-3 text-sm font-medium ${
                        isActive
                          ? 'bg-primary-soft text-primary-ink'
                          : 'text-ink hover:bg-surface-muted'
                      }`
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
            </div>

            <div className="mt-4 border-t border-border pt-3">
              <Button
                variant="secondary"
                className="w-full justify-center"
                onClick={() => void handleLogout()}
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                Cerrar sesión
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
