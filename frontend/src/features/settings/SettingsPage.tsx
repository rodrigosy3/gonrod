import { useState } from 'react';
import {
  BookOpen,
  Clock,
  FileSearch,
  KeyRound,
  Users,
} from 'lucide-react';
import { AuditLogsViewer } from './AuditLogsViewer';
import { BusinessScheduleForm } from './BusinessScheduleForm';
import { CatalogAndIngredientsAdmin } from './CatalogAndIngredientsAdmin';
import { McpTokensAndKillSwitch } from './McpTokensAndKillSwitch';
import { StorePauseControl } from './StorePauseControl';
import { UsersRbacAdmin } from './UsersRbacAdmin';

type SettingsTab = 'schedule' | 'catalog' | 'mcp' | 'users' | 'audit';

const TABS: Array<{ id: SettingsTab; label: string; icon: typeof Clock }> = [
  { id: 'schedule', label: 'Operación y Pausa', icon: Clock },
  { id: 'catalog', label: 'Catálogo e Ingredientes', icon: BookOpen },
  { id: 'mcp', label: 'Seguridad MCP / PATs', icon: KeyRound },
  { id: 'users', label: 'Usuarios RBAC', icon: Users },
  { id: 'audit', label: 'Auditoría', icon: FileSearch },
];

export function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>('schedule');

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-ink">Ajustes y Administración</h1>
        <p className="text-xs text-ink-muted">
          Configuración operativa, carta e ingredientes, tokens MCP, control RBAC y bitácora.
        </p>
      </div>

      {/* Accessible tab navigation */}
      <div
        role="tablist"
        aria-label="Secciones de ajustes"
        className="flex flex-wrap gap-1.5 border-b border-border pb-2"
      >
        {TABS.map((tab) => {
          const Icon = tab.icon;
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex min-h-[40px] items-center gap-2 rounded-lg px-3 text-sm font-medium transition-colors lg:min-h-[36px] ${
                selected
                  ? 'bg-primary text-white'
                  : 'border border-border bg-surface text-ink-muted hover:bg-surface-muted hover:text-ink'
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      <div role="tabpanel">
        {activeTab === 'schedule' && (
          <div className="space-y-4">
            <StorePauseControl />
            <BusinessScheduleForm />
          </div>
        )}
        {activeTab === 'catalog' && <CatalogAndIngredientsAdmin />}
        {activeTab === 'mcp' && <McpTokensAndKillSwitch />}
        {activeTab === 'users' && <UsersRbacAdmin />}
        {activeTab === 'audit' && <AuditLogsViewer />}
      </div>
    </div>
  );
}
