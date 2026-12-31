import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Save } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { storeApi } from '../../api/storeApi';
import type {
  BusinessSettingsResponse,
  ReportScheduleItemResponse,
  ReportScope,
  TriggerMode,
} from '../../api/types';
import { Button, Card, ErrorRetryState, LoadingState } from '../../components/ui';

const ISO_DAYS: Array<{ value: number; label: string }> = [
  { value: 1, label: 'Lun' },
  { value: 2, label: 'Mar' },
  { value: 3, label: 'Mié' },
  { value: 4, label: 'Jue' },
  { value: 5, label: 'Vie' },
  { value: 6, label: 'Sáb' },
  { value: 7, label: 'Dom' },
];

function trimSeconds(timeStr: string | null): string {
  if (!timeStr) {
    return '';
  }
  return timeStr.slice(0, 5);
}

export function BusinessScheduleForm() {
  const [settings, setSettings] = useState<BusinessSettingsResponse | null>(null);
  const [schedules, setSchedules] = useState<ReportScheduleItemResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Editable form fields
  const [cutoffTime, setCutoffTime] = useState('04:00');
  const [openTime, setOpenTime] = useState('18:00');
  const [closeTime, setCloseTime] = useState('23:00');
  const [graceMinutes, setGraceMinutes] = useState('60');
  const [nonWorkingDays, setNonWorkingDays] = useState<number[]>([]);
  const [defaultOpeningCash, setDefaultOpeningCash] = useState('50.00');
  const [doughShelfLifeDays, setDoughShelfLifeDays] = useState('3');
  const [negativeStockHours, setNegativeStockHours] = useState('4');
  const [telegramEnabled, setTelegramEnabled] = useState(true);

  const [savingSettings, setSavingSettings] = useState(false);
  const [savingSchedules, setSavingSchedules] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [settingsRes, schedulesRes] = await Promise.all([
        storeApi.getSettings(),
        storeApi.getReportSchedules(),
      ]);
      setSettings(settingsRes);
      setSchedules(schedulesRes);
      setCutoffTime(trimSeconds(settingsRes.business_day_cutoff_time));
      setOpenTime(trimSeconds(settingsRes.reference_open_time));
      setCloseTime(trimSeconds(settingsRes.reference_close_time));
      setGraceMinutes(String(settingsRes.post_close_grace_minutes));
      setNonWorkingDays(settingsRes.non_working_days);
      setDefaultOpeningCash(settingsRes.default_opening_cash);
      setDoughShelfLifeDays(String(settingsRes.dough_shelf_life_days));
      setNegativeStockHours(String(settingsRes.negative_stock_alert_hours));
      setTelegramEnabled(settingsRes.telegram_reports_enabled);
    } catch (err) {
      console.error('[BusinessScheduleForm] Failed to load settings:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar la configuración del negocio.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const toggleNonWorkingDay = (day: number) => {
    setNonWorkingDays((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day].sort((a, b) => a - b),
    );
  };

  const handleSaveSettings = async (event: FormEvent) => {
    event.preventDefault();
    setSavingSettings(true);
    setFeedback(null);
    setSaveError(null);
    try {
      const updated = await storeApi.updateSettings({
        business_day_cutoff_time: `${cutoffTime}:00`,
        reference_open_time: `${openTime}:00`,
        reference_close_time: `${closeTime}:00`,
        post_close_grace_minutes: Number(graceMinutes),
        non_working_days: nonWorkingDays,
        default_opening_cash: Number(defaultOpeningCash).toFixed(2),
        dough_shelf_life_days: Number(doughShelfLifeDays),
        negative_stock_alert_hours: Number(negativeStockHours),
        telegram_reports_enabled: telegramEnabled,
      });
      setSettings(updated);
      setFeedback('Parámetros operativos guardados correctamente.');
    } catch (err) {
      console.error('[BusinessScheduleForm] Failed to update settings:', err);
      setSaveError(
        err instanceof ApiError
          ? err.message
          : 'No se pudieron guardar los parámetros operativos.',
      );
    } finally {
      setSavingSettings(false);
    }
  };

  const updateScheduleField = (
    index: number,
    patch: Partial<ReportScheduleItemResponse>,
  ) => {
    setSchedules((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item)),
    );
  };

  const handleSaveSchedules = async (event: FormEvent) => {
    event.preventDefault();
    setSavingSchedules(true);
    setFeedback(null);
    setSaveError(null);
    try {
      const updated = await storeApi.updateReportSchedules({
        schedules: schedules.map((item) => ({
          slot_code: item.slot_code,
          trigger_mode: item.trigger_mode,
          scheduled_time:
            item.trigger_mode === 'FIXED_TIME' && item.scheduled_time
              ? item.scheduled_time.length === 5
                ? `${item.scheduled_time}:00`
                : item.scheduled_time
              : null,
          report_scope: item.report_scope,
          is_active: item.is_active,
        })),
      });
      setSchedules(updated);
      setFeedback('Horarios de reportes Telegram actualizados.');
    } catch (err) {
      console.error('[BusinessScheduleForm] Failed to update schedules:', err);
      setSaveError(
        err instanceof ApiError
          ? err.message
          : 'No se pudieron guardar los horarios de reportes.',
      );
    } finally {
      setSavingSchedules(false);
    }
  };

  if (loading && !settings) {
    return <LoadingState label="Cargando configuración operativa..." />;
  }

  if (error && !settings) {
    return (
      <ErrorRetryState
        title="Error al cargar parámetros"
        message={error}
        onRetry={() => void loadData()}
      />
    );
  }

  return (
    <div className="space-y-4">
      {feedback && (
        <p
          role="status"
          className="rounded-lg border border-success/30 bg-success-soft px-3 py-2 text-xs text-success"
        >
          {feedback}
        </p>
      )}
      {saveError && (
        <p
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {saveError}
        </p>
      )}

      <Card
        title="Horarios, Caja Chica y Alertas"
        description={`Zona horaria activa: ${settings?.timezone ?? 'America/Lima'}`}
      >
        <form onSubmit={(e) => void handleSaveSettings(e)} className="grid gap-3 sm:grid-cols-12">
          <div className="sm:col-span-4">
            <label htmlFor="set-open-time" className="mb-1 block text-xs font-medium text-ink">
              Apertura referencial
            </label>
            <input
              id="set-open-time"
              type="time"
              value={openTime}
              onChange={(e) => setOpenTime(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-4">
            <label htmlFor="set-close-time" className="mb-1 block text-xs font-medium text-ink">
              Cierre referencial
            </label>
            <input
              id="set-close-time"
              type="time"
              value={closeTime}
              onChange={(e) => setCloseTime(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-4">
            <label htmlFor="set-cutoff-time" className="mb-1 block text-xs font-medium text-ink">
              Hora de corte contable
            </label>
            <input
              id="set-cutoff-time"
              type="time"
              value={cutoffTime}
              onChange={(e) => setCutoffTime(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="set-grace-min" className="mb-1 block text-xs font-medium text-ink">
              Gracia post-cierre (min)
            </label>
            <input
              id="set-grace-min"
              type="number"
              min="0"
              max="720"
              value={graceMinutes}
              onChange={(e) => setGraceMinutes(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="set-opening-cash" className="mb-1 block text-xs font-medium text-ink">
              Caja chica base (S/)
            </label>
            <input
              id="set-opening-cash"
              type="number"
              step="0.01"
              min="0"
              value={defaultOpeningCash}
              onChange={(e) => setDefaultOpeningCash(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="set-dough-days" className="mb-1 block text-xs font-medium text-ink">
              Vida útil masas (días)
            </label>
            <input
              id="set-dough-days"
              type="number"
              min="1"
              max="30"
              value={doughShelfLifeDays}
              onChange={(e) => setDoughShelfLifeDays(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="set-neg-hours" className="mb-1 block text-xs font-medium text-ink">
              Alerta stock negativo (h)
            </label>
            <input
              id="set-neg-hours"
              type="number"
              min="1"
              max="24"
              value={negativeStockHours}
              onChange={(e) => setNegativeStockHours(e.target.value)}
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          {/* Non-working days ISO 1..7 */}
          <div className="sm:col-span-12">
            <span className="mb-1.5 block text-xs font-medium text-ink">
              Días no laborables (descanso semanal)
            </span>
            <div className="flex flex-wrap gap-2">
              {ISO_DAYS.map((day) => {
                const selected = nonWorkingDays.includes(day.value);
                return (
                  <button
                    key={day.value}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleNonWorkingDay(day.value)}
                    className={`h-9 rounded-lg border px-3 text-xs font-medium transition-colors ${
                      selected
                        ? 'border-primary bg-primary text-white'
                        : 'border-border bg-surface text-ink hover:bg-surface-muted'
                    }`}
                  >
                    {day.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 sm:col-span-12">
            <label className="inline-flex items-center gap-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={telegramEnabled}
                onChange={(e) => setTelegramEnabled(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              Reportes automáticos por Telegram activos
            </label>

            <Button type="submit" size="sm" loading={savingSettings}>
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              Guardar parámetros
            </Button>
          </div>
        </form>
      </Card>

      <Card
        title="Programación de reportes Telegram"
        description="Configura los disparos híbridos al cierre o por hora fija."
      >
        <form onSubmit={(e) => void handleSaveSchedules(e)} className="space-y-3">
          {schedules.map((sched, index) => (
            <div
              key={sched.id || sched.slot_code}
              className="grid items-center gap-2 rounded-lg border border-border bg-surface-muted/40 p-3 sm:grid-cols-12"
            >
              <div className="sm:col-span-3">
                <span className="font-mono text-xs font-semibold text-ink">
                  {sched.slot_code}
                </span>
              </div>

              <div className="sm:col-span-3">
                <label className="sr-only" htmlFor={`sched-mode-${index}`}>
                  Modo de disparo
                </label>
                <select
                  id={`sched-mode-${index}`}
                  value={sched.trigger_mode}
                  onChange={(e) =>
                    updateScheduleField(index, {
                      trigger_mode: e.target.value as TriggerMode,
                      scheduled_time:
                        e.target.value === 'FIXED_TIME'
                          ? sched.scheduled_time ?? '09:00:00'
                          : null,
                    })
                  }
                  className="h-9 w-full rounded-lg border border-border bg-surface px-2 text-xs text-ink"
                >
                  <option value="HYBRID_CLOSE">Híbrido al cierre</option>
                  <option value="FIXED_TIME">Hora fija</option>
                </select>
              </div>

              <div className="sm:col-span-2">
                {sched.trigger_mode === 'FIXED_TIME' ? (
                  <input
                    type="time"
                    aria-label={`Hora programada ${sched.slot_code}`}
                    value={trimSeconds(sched.scheduled_time)}
                    onChange={(e) =>
                      updateScheduleField(index, { scheduled_time: `${e.target.value}:00` })
                    }
                    required
                    className="h-9 w-full rounded-lg border border-border bg-surface px-2 text-xs tabular-nums text-ink"
                  />
                ) : (
                  <span className="text-xs italic text-ink-muted">Al cerrar</span>
                )}
              </div>

              <div className="sm:col-span-2">
                <select
                  aria-label={`Alcance ${sched.slot_code}`}
                  value={sched.report_scope}
                  onChange={(e) =>
                    updateScheduleField(index, {
                      report_scope: e.target.value as ReportScope,
                    })
                  }
                  className="h-9 w-full rounded-lg border border-border bg-surface px-2 text-xs text-ink"
                >
                  <option value="CURRENT_DAY">Día actual</option>
                  <option value="PREVIOUS_DAY">Día anterior</option>
                </select>
              </div>

              <div className="flex justify-end sm:col-span-2">
                <label className="inline-flex items-center gap-1.5 text-xs text-ink">
                  <input
                    type="checkbox"
                    checked={sched.is_active}
                    onChange={(e) =>
                      updateScheduleField(index, { is_active: e.target.checked })
                    }
                    className="h-4 w-4 accent-primary"
                  />
                  Activo
                </label>
              </div>
            </div>
          ))}

          <div className="flex justify-end">
            <Button type="submit" size="sm" loading={savingSchedules}>
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              Guardar horarios
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
