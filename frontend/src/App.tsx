import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ErrorBoundary } from './components/ui';
import { AuthProvider } from './features/auth/AuthContext';
import { DeviceSessionsPanel } from './features/auth/DeviceSessionsPanel';
import { LoginPage } from './features/auth/LoginPage';
import { RequireRole } from './features/auth/RequireRole';
import { ModulePlaceholderPage } from './features/placeholders/ModulePlaceholderPage';
import { AppShell } from './features/store-status/AppShell';
import { StoreStatusProvider } from './features/store-status/StoreStatusContext';

export function AppRoutes() {
  return (
    <AuthProvider>
      <StoreStatusProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />

          <Route element={<RequireRole />}>
            <Route element={<AppShell />}>
              <Route index element={<Navigate to="/pos" replace />} />
              <Route
                path="/pos"
                element={
                  <ModulePlaceholderPage
                    title="Pedidos / POS"
                    description="Toma rápida de pedidos, Mitad y Mitad, pool revendible e impresión térmica 58 mm."
                    handoffLabel="Handoff 07"
                  />
                }
              />
              <Route
                path="/tickets"
                element={
                  <ModulePlaceholderPage
                    title="Tablero #Ticket"
                    description="Buscador rápido por número de ticket, estados operativos y reimpresión."
                    handoffLabel="Handoff 07"
                  />
                }
              />
              <Route
                path="/cash"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <ModulePlaceholderPage
                      title="Cuadre y Egresos"
                      description="Resumen diario de caja, conciliación Yape, vueltos y gastos variables."
                      handoffLabel="Handoff 08"
                    />
                  </RequireRole>
                }
              />
              <Route
                path="/inventory"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <ModulePlaceholderPage
                      title="Inventario y Mermas"
                      description="Lotes FIFO de masas, cajas por tamaño, queso en gramos y registro de mermas."
                      handoffLabel="Handoff 08"
                    />
                  </RequireRole>
                }
              />
              <Route
                path="/reminders"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <ModulePlaceholderPage
                      title="Recordatorios SUNAT"
                      description="Seguimiento de boletas y facturas pendientes con autocompletado DNI/RUC."
                      handoffLabel="Handoff 08"
                    />
                  </RequireRole>
                }
              />
              <Route
                path="/reports/monthly"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN']}>
                    <ModulePlaceholderPage
                      title="Reporte Mensual"
                      description="Agregados deterministas mensuales e impresión limpia en formato A4."
                      handoffLabel="Handoff 08"
                    />
                  </RequireRole>
                }
              />
              <Route
                path="/settings"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN']}>
                    <ModulePlaceholderPage
                      title="Ajustes y Usuarios"
                      description="Parámetros de tienda, horarios de reportes, usuarios RBAC, PATs MCP y auditoría."
                      handoffLabel="Handoff 08"
                    />
                  </RequireRole>
                }
              />
              <Route path="/sessions" element={<DeviceSessionsPanel />} />
            </Route>
          </Route>

          <Route path="*" element={<Navigate to="/pos" replace />} />
        </Routes>
      </StoreStatusProvider>
    </AuthProvider>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </ErrorBoundary>
  );
}
