import { useEffect, useMemo, useState } from 'react';
import { Check, Minus, Plus } from 'lucide-react';
import type {
  CatalogResponse,
  HalfSide,
  IngredientResponse,
  ProductResponse,
  VariantResponse,
} from '../../api/types';
import { Badge, Button, Modal } from '../../components/ui';
import { formatMoney } from './posTypes';

interface FamiliarOption {
  product: ProductResponse;
  variant: VariantResponse;
}

export interface HalfAndHalfConfirmPayload {
  first: FamiliarOption;
  second: FamiliarOption;
  customIngredients: Array<{ ingredient: IngredientResponse; half_side: HalfSide }>;
  extraCheeseQty: number;
  computedUnitPrice: number;
}

export interface HalfAndHalfModalProps {
  open: boolean;
  catalog: CatalogResponse;
  onClose: () => void;
  onConfirm: (payload: HalfAndHalfConfirmPayload) => void;
}

export function HalfAndHalfModal({
  open,
  catalog,
  onClose,
  onConfirm,
}: HalfAndHalfModalProps) {
  const familiarOptions = useMemo<FamiliarOption[]>(() => {
    const items: FamiliarOption[] = [];
    const sortedProducts = [...catalog.products]
      .filter((p) => p.is_active && (p.category === 'PIZZA' || p.category === 'CUSTOM_PIZZA'))
      .sort((a, b) => a.sort_order - b.sort_order);

    for (const product of sortedProducts) {
      const familiarVariant = product.variants.find(
        (v) => v.is_active && v.size_code === 'FAMILIAR',
      );
      if (familiarVariant) {
        items.push({ product, variant: familiarVariant });
      }
    }
    return items;
  }, [catalog.products]);

  const customOptions = useMemo(
    () =>
      catalog.ingredients
        .filter((ing) => ing.is_active && ing.is_custom_option)
        .sort((a, b) => a.name.localeCompare(b.name)),
    [catalog.ingredients],
  );

  const [firstVariantId, setFirstVariantId] = useState<string>('');
  const [secondVariantId, setSecondVariantId] = useState<string>('');
  const [firstCustomIds, setFirstCustomIds] = useState<string[]>([]);
  const [secondCustomIds, setSecondCustomIds] = useState<string[]>([]);
  const [extraCheeseQty, setExtraCheeseQty] = useState(0);

  useEffect(() => {
    if (open) {
      setFirstVariantId(familiarOptions[0]?.variant.id ?? '');
      setSecondVariantId(familiarOptions[1]?.variant.id ?? familiarOptions[0]?.variant.id ?? '');
      setFirstCustomIds([]);
      setSecondCustomIds([]);
      setExtraCheeseQty(0);
    }
  }, [open, familiarOptions]);

  const firstSelected = familiarOptions.find((o) => o.variant.id === firstVariantId) ?? null;
  const secondSelected = familiarOptions.find((o) => o.variant.id === secondVariantId) ?? null;

  const firstNeedsCustom = Boolean(firstSelected?.product.is_customizable);
  const secondNeedsCustom = Boolean(secondSelected?.product.is_customizable);
  const firstLimit = firstSelected?.product.included_ingredients_limit || 4;
  const secondLimit = secondSelected?.product.included_ingredients_limit || 4;

  const baseMaxPrice =
    firstSelected && secondSelected
      ? Math.max(Number(firstSelected.variant.price), Number(secondSelected.variant.price))
      : 0;
  const totalUnitPrice = baseMaxPrice + extraCheeseQty * Number(catalog.extra_cheese_price);

  const toggleCustomForSide = (side: 'FIRST_HALF' | 'SECOND_HALF', ingId: string) => {
    const setter = side === 'FIRST_HALF' ? setFirstCustomIds : setSecondCustomIds;
    const limit = side === 'FIRST_HALF' ? firstLimit : secondLimit;
    setter((prev) => {
      if (prev.includes(ingId)) {
        return prev.filter((id) => id !== ingId);
      }
      if (prev.length >= limit) {
        return prev;
      }
      return [...prev, ingId];
    });
  };

  const canConfirm =
    Boolean(firstSelected && secondSelected) &&
    (!firstNeedsCustom || firstCustomIds.length > 0) &&
    (!secondNeedsCustom || secondCustomIds.length > 0);

  const handleConfirm = () => {
    if (!firstSelected || !secondSelected || !canConfirm) {
      return;
    }
    const customIngredients: Array<{ ingredient: IngredientResponse; half_side: HalfSide }> = [];
    if (firstNeedsCustom) {
      for (const id of firstCustomIds) {
        const ing = customOptions.find((o) => o.id === id);
        if (ing) customIngredients.push({ ingredient: ing, half_side: 'FIRST_HALF' });
      }
    }
    if (secondNeedsCustom) {
      for (const id of secondCustomIds) {
        const ing = customOptions.find((o) => o.id === id);
        if (ing) customIngredients.push({ ingredient: ing, half_side: 'SECOND_HALF' });
      }
    }
    onConfirm({
      first: firstSelected,
      second: secondSelected,
      customIngredients,
      extraCheeseQty,
      computedUnitPrice: baseMaxPrice,
    });
  };

  return (
    <Modal
      open={open}
      title="Mitad y Mitad — Exclusivo Familiar"
      description="Solo disponible en tamaño Familiar. Se cobra el precio de la variedad mayor."
      onClose={onClose}
      footer={
        <>
          <span className="mr-auto text-sm font-semibold tabular-nums text-ink">
            Precio Familiar: S/ {formatMoney(totalUnitPrice)}
          </span>
          <Button variant="secondary" size="sm" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" size="sm" disabled={!canConfirm} onClick={handleConfirm}>
            Agregar Mitad y Mitad
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="half-first-select" className="mb-1 block text-xs font-semibold text-ink">
              1ra mitad (Familiar)
            </label>
            <select
              id="half-first-select"
              value={firstVariantId}
              onChange={(e) => {
                setFirstVariantId(e.target.value);
                setFirstCustomIds([]);
              }}
              className="min-h-[42px] w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink focus:border-primary focus:outline-none lg:min-h-[38px]"
            >
              {familiarOptions.map((opt) => (
                <option key={opt.variant.id} value={opt.variant.id}>
                  {opt.product.name} — S/ {opt.variant.price}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="half-second-select" className="mb-1 block text-xs font-semibold text-ink">
              2da mitad (Familiar)
            </label>
            <select
              id="half-second-select"
              value={secondVariantId}
              onChange={(e) => {
                setSecondVariantId(e.target.value);
                setSecondCustomIds([]);
              }}
              className="min-h-[42px] w-full rounded-lg border border-border bg-surface px-2.5 text-sm text-ink focus:border-primary focus:outline-none lg:min-h-[38px]"
            >
              {familiarOptions.map((opt) => (
                <option key={opt.variant.id} value={opt.variant.id}>
                  {opt.product.name} — S/ {opt.variant.price}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Live MAX price calculation display */}
        {firstSelected && secondSelected && (
          <div className="flex items-center justify-between rounded-lg border border-border bg-surface-muted/70 px-3 py-2 text-xs">
            <span className="text-ink-muted">
              MAX(S/ {firstSelected.variant.price}, S/ {secondSelected.variant.price})
            </span>
            <Badge tone="primary" className="tabular-nums font-bold">
              Base: S/ {formatMoney(baseMaxPrice)}
            </Badge>
          </div>
        )}

        {/* Custom ingredients selector if 1st half is Personalizada */}
        {firstNeedsCustom && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-ink">Ingredientes 1ra mitad (máx. {firstLimit})</p>
              <span className="text-xs tabular-nums text-ink-muted">
                {firstCustomIds.length} / {firstLimit}
              </span>
            </div>
            <div className="grid max-h-32 grid-cols-2 gap-1 overflow-y-auto">
              {customOptions.map((ing) => {
                const selected = firstCustomIds.includes(ing.id);
                const disabled = !selected && firstCustomIds.length >= firstLimit;
                return (
                  <button
                    key={`h1-${ing.id}`}
                    type="button"
                    disabled={disabled}
                    aria-pressed={selected}
                    onClick={() => toggleCustomForSide('FIRST_HALF', ing.id)}
                    className={`flex items-center justify-between rounded-md border px-2 py-1 text-xs ${
                      selected
                        ? 'border-primary bg-primary-soft text-primary-ink'
                        : 'border-border bg-surface text-ink disabled:opacity-45'
                    }`}
                  >
                    <span className="truncate">{ing.name}</span>
                    {selected && <Check className="h-3 w-3 shrink-0" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Custom ingredients selector if 2nd half is Personalizada */}
        {secondNeedsCustom && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-ink">Ingredientes 2da mitad (máx. {secondLimit})</p>
              <span className="text-xs tabular-nums text-ink-muted">
                {secondCustomIds.length} / {secondLimit}
              </span>
            </div>
            <div className="grid max-h-32 grid-cols-2 gap-1 overflow-y-auto">
              {customOptions.map((ing) => {
                const selected = secondCustomIds.includes(ing.id);
                const disabled = !selected && secondCustomIds.length >= secondLimit;
                return (
                  <button
                    key={`h2-${ing.id}`}
                    type="button"
                    disabled={disabled}
                    aria-pressed={selected}
                    onClick={() => toggleCustomForSide('SECOND_HALF', ing.id)}
                    className={`flex items-center justify-between rounded-md border px-2 py-1 text-xs ${
                      selected
                        ? 'border-primary bg-primary-soft text-primary-ink'
                        : 'border-border bg-surface text-ink disabled:opacity-45'
                    }`}
                  >
                    <span className="truncate">{ing.name}</span>
                    {selected && <Check className="h-3 w-3 shrink-0" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Extra cheese */}
        <div className="flex items-center justify-between rounded-lg border border-border bg-surface-muted/50 px-3 py-2">
          <div>
            <p className="text-xs font-semibold text-ink">Queso extra</p>
            <p className="text-[11px] tabular-nums text-ink-muted">
              +S/ {catalog.extra_cheese_price} por porción
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-label="Disminuir queso extra mitad y mitad"
              disabled={extraCheeseQty <= 0}
              onClick={() => setExtraCheeseQty((q) => Math.max(0, q - 1))}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-surface text-ink disabled:opacity-40"
            >
              <Minus className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <span className="w-5 text-center text-sm font-semibold tabular-nums">
              {extraCheeseQty}
            </span>
            <button
              type="button"
              aria-label="Aumentar queso extra mitad y mitad"
              onClick={() => setExtraCheeseQty((q) => q + 1)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-surface text-ink"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
