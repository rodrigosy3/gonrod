import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, FileText, PlusCircle, RefreshCw, Search, XCircle } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { lookupApi } from '../../api/lookupApi';
import { remindersApi } from '../../api/remindersApi';
import type {
  DocumentType,
  InvoiceDocumentType,
  InvoiceReminderResponse,
  InvoiceReminderStatus,
} from '../../api/types';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorRetryState,
  LoadingState,
} from '../../components/ui';

const STATUS_LABELS: Record<InvoiceReminderStatus, string> = {
  PENDING: 'Pendiente',
  ISSUED: 'Emitido',
  CANCELLED: 'Anulado',
};

export function BillingRemindersPage() {
  const [statusFilter, setStatusFilter] = useState<InvoiceReminderStatus | 'ALL'>('PENDING');
  const [reminders, setReminders] = useState<InvoiceReminderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Create form state
  const [docType, setDocType] = useState<InvoiceDocumentType>('BOLETA');
  const [docNumber, setDocNumber] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [amount, setAmount] = useState('');
  const [notes, setNotes] = useState('');
  const [lookupBusy, setLookupBusy] = useState(false);
  const [lookupHint, setLookupHint] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const loadReminders = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await remindersApi.listReminders(
        statusFilter === 'ALL' ? undefined : { status: statusFilter },
      );
      setReminders(data);
    } catch (err) {
      console.error('[BillingRemindersPage] Failed to list reminders:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudieron cargar los recordatorios SUNAT.',
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadReminders();
  }, [loadReminders]);

  const handleLookupDocument = async () => {
    const clean = docNumber.trim();
    const lookupType: DocumentType = docType === 'FACTURA' ? 'RUC' : 'DNI';
    const expectedLen = lookupType === 'RUC' ? 11 : 8;
    if (clean.length !== expectedLen) {
      setLookupHint(`Ingresa un ${lookupType} de ${expectedLen} dígitos para consultar.`);
      return;
    }

    setLookupBusy(true);
    setLookupHint(null);
    try {
      const res = await lookupApi.resolveDocument(lookupType, clean);
      if (res.display_name) {
        setCustomerName(res.display_name);
        setLookupHint(`Autocompletado (${res.source === 'CACHE' ? 'caché' : 'Decolecta'}).`);
      } else {
        setLookupHint('Sin coincidencia externa; puedes ingresar el nombre manualmente.');
      }
    } catch (err) {
      console.error('[BillingRemindersPage] Lookup failed:', err);
      setLookupHint('Consulta externa no disponible; ingresa el nombre manualmente.');
    } finally {
      setLookupBusy(false);
    }
  };

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);

    const parsedAmount = Number(amount);
    if (!docNumber.trim()) {
      setFormError('Ingresa el DNI o RUC del cliente.');
      return;
    }
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setFormError('Ingresa un monto mayor a 0.');
      return;
    }

    setCreating(true);
    try {
      await remindersApi.createReminder({
        document_type: docType,
        customer_document_number: docNumber.trim(),
        customer_name: customerName.trim() || null,
        amount: parsedAmount.toFixed(2),
        notes: notes.trim() || null,
      });
      setDocNumber('');
      setCustomerName('');
      setAmount('');
      setNotes('');
      setLookupHint(null);
      await loadReminders();
    } catch (err) {
      console.error('[BillingRemindersPage] Failed to create reminder:', err);
      setFormError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo registrar el recordatorio.',
      );
    } finally {
      setCreating(false);
    }
  };

  const handleResolve = async (reminderId: string, status: 'ISSUED' | 'CANCELLED') => {
    setBusyId(reminderId);
    setError(null);
    try {
      await remindersApi.updateReminder(reminderId, { status });
      await loadReminders();
    } catch (err) {
      console.error('[BillingRemindersPage] Failed to update reminder:', err);
      setError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo actualizar el estado del recordatorio.',
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-ink">Recordatorios de Boletas y Facturas</h1>
          <p className="text-xs text-ink-muted">
            Seguimiento manual de comprobantes por emitir en portal SUNAT con autocompletado DNI/RUC.
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          loading={loading}
          onClick={() => void loadReminders()}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Actualizar
        </Button>
      </div>

      {/* Create reminder form */}
      <Card title="Nuevo recordatorio">
        <form onSubmit={(e) => void handleCreate(e)} className="grid gap-3 sm:grid-cols-12">
          <div className="sm:col-span-2">
            <label htmlFor="rem-doc-type" className="mb-1 block text-xs font-medium text-ink">
              Comprobante
            </label>
            <select
              id="rem-doc-type"
              value={docType}
              onChange={(e) => {
                setDocType(e.target.value as InvoiceDocumentType);
                setLookupHint(null);
              }}
              className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
            >
              <option value="BOLETA">Boleta (DNI)</option>
              <option value="FACTURA">Factura (RUC)</option>
            </select>
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="rem-doc-number" className="mb-1 block text-xs font-medium text-ink">
              {docType === 'FACTURA' ? 'RUC (11 dígitos)' : 'DNI (8 dígitos)'}
            </label>
            <div className="flex gap-1.5">
              <input
                id="rem-doc-number"
                type="text"
                value={docNumber}
                onChange={(e) => setDocNumber(e.target.value)}
                placeholder={docType === 'FACTURA' ? '20123456789' : '12345678'}
                maxLength={15}
                required
                className="h-11 min-w-0 flex-1 rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
              />
              <Button
                type="button"
                size="sm"
                variant="secondary"
                loading={lookupBusy}
                onClick={() => void handleLookupDocument()}
                aria-label="Consultar DNI o RUC"
              >
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            </div>
          </div>

          <div className="sm:col-span-4">
            <label htmlFor="rem-name" className="mb-1 block text-xs font-medium text-ink">
              Nombre / Razón social
            </label>
            <input
              id="rem-name"
              type="text"
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
              placeholder="Autocompletado o manual"
              maxLength={255}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-3">
            <label htmlFor="rem-amount" className="mb-1 block text-xs font-medium text-ink">
              Monto (S/)
            </label>
            <input
              id="rem-amount"
              type="number"
              step="0.01"
              min="0.01"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="0.00"
              required
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
            />
          </div>

          <div className="sm:col-span-9">
            <label htmlFor="rem-notes" className="mb-1 block text-xs font-medium text-ink">
              Notas (opc.)
            </label>
            <input
              id="rem-notes"
              type="text"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Ej. Enviar constancia por WhatsApp"
              maxLength={1000}
              className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink lg:h-9"
            />
          </div>

          <div className="flex items-end sm:col-span-3">
            <Button type="submit" size="sm" loading={creating} className="w-full">
              <PlusCircle className="h-4 w-4" aria-hidden="true" />
              Guardar recordatorio
            </Button>
          </div>

          {lookupHint && (
            <p className="text-xs text-ink-muted sm:col-span-12">{lookupHint}</p>
          )}
          {formError && (
            <p role="alert" className="text-xs text-danger sm:col-span-12">
              {formError}
            </p>
          )}
        </form>
      </Card>

      {/* Filter & List */}
      <Card
        title="Listado de recordatorios"
        actions={
          <div className="flex gap-1.5" role="group" aria-label="Filtrar por estado">
            {(['PENDING', 'ISSUED', 'CANCELLED', 'ALL'] as const).map((key) => (
              <Button
                key={key}
                size="sm"
                variant={statusFilter === key ? 'primary' : 'ghost'}
                onClick={() => setStatusFilter(key)}
              >
                {key === 'ALL' ? 'Todos' : STATUS_LABELS[key]}
              </Button>
            ))}
          </div>
        }
      >
        {loading && reminders.length === 0 ? (
          <LoadingState label="Cargando recordatorios..." />
        ) : error ? (
          <ErrorRetryState
            title="Error al cargar recordatorios"
            message={error}
            onRetry={() => void loadReminders()}
          />
        ) : reminders.length === 0 ? (
          <EmptyState
            title="Sin recordatorios"
            description="No existen comprobantes en el estado seleccionado."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Recordatorios SUNAT">
            {reminders.map((rem) => (
              <li
                key={rem.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <FileText className="h-4 w-4 text-primary-ink" aria-hidden="true" />
                    <Badge tone={rem.document_type === 'FACTURA' ? 'primary' : 'neutral'}>
                      {rem.document_type}
                    </Badge>
                    <span className="font-mono text-sm font-semibold tabular-nums text-ink">
                      {rem.customer_document_number}
                    </span>
                    <span className="text-sm font-medium text-ink">{rem.customer_name}</span>
                    <Badge
                      tone={
                        rem.status === 'ISSUED'
                          ? 'success'
                          : rem.status === 'CANCELLED'
                            ? 'neutral'
                            : 'warning'
                      }
                    >
                      {STATUS_LABELS[rem.status]}
                    </Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    <span className="font-semibold tabular-nums text-ink">S/ {rem.amount}</span>
                    {' · '}
                    <span className="tabular-nums">{rem.business_date}</span>
                    {rem.notes ? ` · ${rem.notes}` : ''}
                  </p>
                </div>

                {rem.status === 'PENDING' && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      loading={busyId === rem.id}
                      disabled={busyId !== null}
                      onClick={() => void handleResolve(rem.id, 'ISSUED')}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Marcar emitido
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId !== null}
                      onClick={() => void handleResolve(rem.id, 'CANCELLED')}
                    >
                      <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      Anular
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
