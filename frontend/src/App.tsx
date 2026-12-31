import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ErrorBoundary } from './components/ui';
import { AuthProvider } from './features/auth/AuthContext';
import { DeviceSessionsPanel } from './features/auth/DeviceSessionsPanel';
import { LoginPage } from './features/auth/LoginPage';
import { RequireRole } from './features/auth/RequireRole';
import { DailyCashPage } from './features/cash/DailyCashPage';
import { InventoryPage } from './features/inventory/InventoryPage';
import { ActiveOrdersBoard } from './features/pos/ActiveOrdersBoard';
import { PosPage } from './features/pos/PosPage';
import { BillingRemindersPage } from './features/reminders/BillingRemindersPage';
import { MonthlyReportPage } from './features/reports/MonthlyReportPage';
import { SettingsPage } from './features/settings/SettingsPage';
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
              <Route path="/pos" element={<PosPage />} />
              <Route path="/tickets" element={<ActiveOrdersBoard />} />
              <Route
                path="/cash"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <DailyCashPage />
                  </RequireRole>
                }
              />
              <Route
                path="/inventory"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <InventoryPage />
                  </RequireRole>
                }
              />
              <Route
                path="/reminders"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN', 'CASHIER']}>
                    <BillingRemindersPage />
                  </RequireRole>
                }
              />
              <Route
                path="/reports/monthly"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN']}>
                    <MonthlyReportPage />
                  </RequireRole>
                }
              />
              <Route
                path="/settings"
                element={
                  <RequireRole allowedRoles={['OWNER', 'ADMIN']}>
                    <SettingsPage />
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
