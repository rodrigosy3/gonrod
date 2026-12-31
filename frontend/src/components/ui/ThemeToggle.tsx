import { useEffect, useState } from 'react';
import { Moon, Sun } from 'lucide-react';

export const THEME_STORAGE_KEY = 'gonrod_theme';
export type ThemeMode = 'light' | 'dark';

function readInitialTheme(): ThemeMode {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === 'dark' || stored === 'light') {
      return stored;
    }
  } catch (err) {
    console.error('[ThemeToggle] Unable to read theme preference from localStorage:', err);
  }
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
}

export interface ThemeToggleProps {
  compact?: boolean;
}

export function ThemeToggle({ compact = false }: ThemeToggleProps) {
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    try {
      // Only visual theme preference is permitted in localStorage
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch (err) {
      console.error('[ThemeToggle] Unable to save theme preference:', err);
    }
  }, [theme]);

  const isDark = theme === 'dark';

  return (
    <button
      type="button"
      onClick={() => setTheme(isDark ? 'light' : 'dark')}
      aria-pressed={isDark}
      aria-label={isDark ? 'Cambiar a tema claro' : 'Cambiar a tema oscuro'}
      title={isDark ? 'Cambiar a tema claro' : 'Cambiar a tema oscuro'}
      className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-2 rounded-lg border border-border bg-surface px-2.5 text-sm font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink lg:min-h-[36px] lg:min-w-[36px]"
    >
      {isDark ? (
        <Sun className="h-4 w-4 text-warning" aria-hidden="true" />
      ) : (
        <Moon className="h-4 w-4" aria-hidden="true" />
      )}
      {!compact && <span className="hidden xl:inline">{isDark ? 'Claro' : 'Oscuro'}</span>}
    </button>
  );
}
