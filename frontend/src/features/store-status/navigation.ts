import {
  BarChart3,
  Boxes,
  FileText,
  ReceiptText,
  Settings,
  Smartphone,
  UtensilsCrossed,
  Wallet,
  type LucideIcon,
} from 'lucide-react';
import type { StaffRole } from '../../api/types';

export interface NavItemConfig {
  id: string;
  path: string;
  label: string;
  shortLabel: string;
  icon: LucideIcon;
  allowedRoles: readonly StaffRole[];
  showStockIndicator?: boolean;
}

export const ROLE_LABELS: Record<StaffRole, string> = {
  OWNER: 'Propietario',
  ADMIN: 'Administrador',
  CASHIER: 'Caja',
  WAITER: 'Mozo',
};

// Strictly aligned with Handoff 06 Sec. 2.3 RBAC navigation matrix
export const APP_NAVIGATION: readonly NavItemConfig[] = [
  {
    id: 'pos',
    path: '/pos',
    label: 'Pedidos / POS',
    shortLabel: 'POS',
    icon: UtensilsCrossed,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER', 'WAITER'],
  },
  {
    id: 'tickets',
    path: '/tickets',
    label: 'Tablero #Ticket',
    shortLabel: '#Ticket',
    icon: ReceiptText,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER', 'WAITER'],
  },
  {
    id: 'cash',
    path: '/cash',
    label: 'Cuadre y Egresos',
    shortLabel: 'Caja',
    icon: Wallet,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER'],
  },
  {
    id: 'inventory',
    path: '/inventory',
    label: 'Inventario y Mermas',
    shortLabel: 'Stock',
    icon: Boxes,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER'],
    showStockIndicator: true,
  },
  {
    id: 'reminders',
    path: '/reminders',
    label: 'Recordatorios SUNAT',
    shortLabel: 'SUNAT',
    icon: FileText,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER'],
  },
  {
    id: 'monthly-report',
    path: '/reports/monthly',
    label: 'Reporte Mensual',
    shortLabel: 'Reporte',
    icon: BarChart3,
    allowedRoles: ['OWNER', 'ADMIN'],
  },
  {
    id: 'settings',
    path: '/settings',
    label: 'Ajustes y Usuarios',
    shortLabel: 'Ajustes',
    icon: Settings,
    allowedRoles: ['OWNER', 'ADMIN'],
  },
  {
    id: 'sessions',
    path: '/sessions',
    label: 'Sesiones de mi cuenta',
    shortLabel: 'Sesiones',
    icon: Smartphone,
    allowedRoles: ['OWNER', 'ADMIN', 'CASHIER', 'WAITER'],
  },
];

export function getNavigationForRole(role: StaffRole): NavItemConfig[] {
  return APP_NAVIGATION.filter((item) => item.allowedRoles.includes(role));
}
