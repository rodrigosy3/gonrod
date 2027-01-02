import { useEffect, useMemo, useState } from 'react';
import { Check } from 'lucide-react';
import type {
  IngredientResponse,
  MoneyString,
  ProductResponse,
  SizeCode,
  VariantResponse,
} from '../../api/types';
import { Badge, Button, Modal } from '../../components/ui';
import { formatMoney, SIZE_FULL_LABELS } from './posTypes';

export interface CustomPizzaConfirmPayload {
  product: ProductResponse;
  variant: VariantResponse;
  selectedIngredients: IngredientResponse[];
  extraCheeseQty: 0 | 1;
}

export interface CustomPizzaModalProps {
  open: boolean;
  product: ProductResponse | null;
  variant: VariantResponse | null;
  ingredients: IngredientResponse[];
  extraCheesePrice: MoneyString;
  onClose: () => void;
  onConfirm: (payload: CustomPizzaConfirmPayload) => void;
}

export function CustomPizzaModal({
  open,
  product,
  variant,
  ingredients,
  extraCheesePrice,
  onClose,
  onConfirm,
}: CustomPizzaModalProps) {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [hasExtraCheese, setHasExtraCheese] = useState(false);

  const maxLimit = product?.included_ingredients_limit || 4;

  // Strictly only ingredients with is_custom_option === true and active (15 seeded options)
  const customOptions = useMemo(
    () =>
      ingredients
        .filter((ing) => ing.is_active && ing.is_custom_option)
        .sort((a, b) => a.name.localeCompare(b.name)),
    [ingredients],
  );

  useEffect(() => {
    if (open) {
      setSelectedIds([]);
      setHasExtraCheese(false);
    }
  }, [open, variant?.id]);

  if (!product || !variant) {
    return null;
  }

  const reachedLimit = selectedIds.length >= maxLimit;
  const sizeLabel = variant.size_code ? SIZE_FULL_LABELS[variant.size_code as SizeCode] : '';
  const unitPrice =
    Number(variant.price) + (hasExtraCheese ? Number(extraCheesePrice) : 0);

  const toggleIngredient = (ingredientId: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(ingredientId)) {
        return prev.filter((id) => id !== ingredientId);
      }
      if (prev.length >= maxLimit) {
        return prev;
      }
      return [...prev, ingredientId];
    });
  };

  const handleConfirm = () => {
    const selected = customOptions.filter((ing) => selectedIds.includes(ing.id));
    onConfirm({
      product,
      variant,
      selectedIngredients: selected,
      extraCheeseQty: hasExtraCheese ? 1 : 0,
    });
  };

  return (
    <Modal
      open={open}
      title={`${product.name} (${sizeLabel})`}
      description="Ya incluye base de salsa de tomate y queso Mozzarella."
      onClose={onClose}
      footer={
        <>
          <span className="mr-auto text-sm font-semibold tabular-nums text-ink">
            Total ítem: S/ {formatMoney(unitPrice)}
          </span>
          <Button variant="secondary" size="sm" onClick={onClose}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={selectedIds.length === 0}
            onClick={handleConfirm}
          >
            Agregar personalizada
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-center justify-between rounded-lg border border-primary/25 bg-primary-soft px-3 py-2 text-xs text-primary-ink">
          <span>Elige hasta {maxLimit} ingredientes (sin costo adicional).</span>
          <Badge tone={reachedLimit ? 'warning' : 'primary'} className="tabular-nums">
            {selectedIds.length} / {maxLimit}
          </Badge>
        </div>

        <div
          role="group"
          aria-label="Opciones de ingredientes para pizza Personalizada"
          className="grid max-h-64 grid-cols-2 gap-1.5 overflow-y-auto pr-0.5"
        >
          {customOptions.map((ing) => {
            const isSelected = selectedIds.includes(ing.id);
            const isDisabled = !isSelected && reachedLimit;
            return (
              <button
                key={ing.id}
                type="button"
                aria-pressed={isSelected}
                disabled={isDisabled}
                onClick={() => toggleIngredient(ing.id)}
                className={`flex min-h-[40px] items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs font-medium transition-colors ${
                  isSelected
                    ? 'border-primary bg-primary-soft text-primary-ink'
                    : 'border-border bg-surface text-ink hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-45'
                }`}
              >
                <span className="truncate">{ing.name}</span>
                {isSelected && <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
              </button>
            );
          })}
        </div>

        {/* Optional extra cheese (binary: 0 or 1) */}
        <label className="flex min-h-[44px] cursor-pointer items-center justify-between gap-3 rounded-lg border border-border bg-surface-muted/50 px-3 py-2 lg:min-h-[38px]">
          <div>
            <span className="block text-xs font-semibold text-ink">Queso extra</span>
            <span className="block text-[11px] tabular-nums text-ink-muted">
              +S/ {extraCheesePrice}
            </span>
          </div>
          <input
            type="checkbox"
            checked={hasExtraCheese}
            onChange={(e) => setHasExtraCheese(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent-primary)]"
          />
        </label>
      </div>
    </Modal>
  );
}
