import { useState, type FormEvent } from 'react';
import { PlusCircle } from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import type {
  ExpenseCategory,
  ExpenseCreateRequest,
  ExpenseResponse,
  PaymentMethod,
} from '../../api/types';
import { Badge, Button, Card, EmptyState } from '../../components/ui';

export interface ExpenseQuickFormProps {
  expenses: ExpenseResponse[];
  onCreateExpense: (payload: ExpenseCreateRequest) => Promise<void>;
}

const CATEGORY_LABELS: Record<ExpenseCategory, string> = {
  INGREDIENTS: 'Insumos',
  PACKAGING: 'Empaques',
  UTILITIES: 'Servicios',
  SUPPLIES: 'Útiles / Limpieza',
  OTHER: 'Otros',
};

const METHOD_LABELS: Record<PaymentMethod, string> = {
  CASH: 'Efectivo',
  YAPE: 'Yape',
  BANK_TRANSFER: 'Transferencia',
  CARD: 'Tarjeta',
};

export function ExpenseQuickForm({ expenses, onCreateExpense }: ExpenseQuickFormProps) {
  const [category, setCategory] = useState<ExpenseCategory>('INGREDIENTS');
  const [description, setDescription] = useState('');
  const [amount, setAmount] = useState('');
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>('CASH');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const parsedAmount = Number(amount);
    if (!description.trim()) {
      setError('Ingresa una descripción breve del egreso.');
      return;
    }
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setError('Ingresa un monto mayor a 0.');
      return;
    }

    setSubmitting(true);
    try {
      await onCreateExpense({
        category,
        description: description.trim(),
        amount: parsedAmount.toFixed(2),
        payment_method: paymentMethod,
      });
      setDescription('');
      setAmount('');
    } catch (err) {
      console.error('[ExpenseQuickForm] Failed to register expense:', err);
      setError(
        err instanceof ApiError ? err.message : 'No se pudo registrar el egreso.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card
      title="Egresos diarios"
      description="Registra compras rápidas o gastos pagados con efectivo de caja o Yape."
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="grid gap-3 sm:grid-cols-12">
        <div className="sm:col-span-3">
          <label htmlFor="expense-category" className="mb-1 block text-xs font-medium text-ink">
            Categoría
          </label>
          <select
            id="expense-category"
            value={category}
            onChange={(e) => setCategory(e.target.value as ExpenseCategory)}
            className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
          >
            {(Object.keys(CATEGORY_LABELS) as ExpenseCategory[]).map((key) => (
              <option key={key} value={key}>
                {CATEGORY_LABELS[key]}
              </option>
            ))}
          </select>
        </div>

        <div className="sm:col-span-4">
          <label htmlFor="expense-desc" className="mb-1 block text-xs font-medium text-ink">
            Descripción
          </label>
          <input
            id="expense-desc"
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Ej. Tomate, albahaca, bolsas..."
            maxLength={255}
            required
            className="h-11 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink placeholder:text-ink-muted lg:h-9"
          />
        </div>

        <div className="sm:col-span-2">
          <label htmlFor="expense-amount" className="mb-1 block text-xs font-medium text-ink">
            Monto (S/)
          </label>
          <input
            id="expense-amount"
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

        <div className="sm:col-span-3">
          <label htmlFor="expense-method" className="mb-1 block text-xs font-medium text-ink">
            Método de pago
          </label>
          <select
            id="expense-method"
            value={paymentMethod}
            onChange={(e) => setPaymentMethod(e.target.value as PaymentMethod)}
            className="h-11 w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink lg:h-9"
          >
            {(Object.keys(METHOD_LABELS) as PaymentMethod[]).map((method) => (
              <option key={method} value={method}>
                {METHOD_LABELS[method]}
              </option>
            ))}
          </select>
        </div>

        {error && (
          <p role="alert" className="text-xs text-danger sm:col-span-12">
            {error}
          </p>
        )}

        <div className="flex justify-end sm:col-span-12">
          <Button type="submit" size="sm" loading={submitting}>
            <PlusCircle className="h-4 w-4" aria-hidden="true" />
            Registrar egreso
          </Button>
        </div>
      </form>

      <div className="mt-4 border-t border-border pt-3">
        {expenses.length === 0 ? (
          <EmptyState
            title="Sin egresos registrados"
            description="Los egresos que registres en esta jornada aparecerán aquí."
          />
        ) : (
          <ul className="divide-y divide-border" aria-label="Lista de egresos del día">
            {expenses.map((expense) => (
              <li
                key={expense.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
              >
                <div className="min-w-0">
                  <span className="font-medium text-ink">{expense.description}</span>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                    <Badge tone="neutral">{CATEGORY_LABELS[expense.category]}</Badge>
                    <Badge tone={expense.payment_method === 'YAPE' ? 'yape' : 'neutral'}>
                      {METHOD_LABELS[expense.payment_method]}
                    </Badge>
                  </div>
                </div>
                <span className="font-semibold tabular-nums text-danger">
                  - S/ {expense.amount}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
