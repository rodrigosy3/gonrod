import { useMemo, useState } from 'react';
import { Package, Pizza, RefreshCw, SlidersHorizontal, Split } from 'lucide-react';
import type {
  CatalogResponse,
  OrderType,
  ProductResponse,
  SizeCode,
  VariantResponse,
} from '../../api/types';
import { Badge, Button, Card, EmptyState } from '../../components/ui';
import { SIZE_FULL_LABELS, SIZE_ORDER, SIZE_SHORT_LABELS } from './posTypes';

export interface ProductGridProps {
  catalog: CatalogResponse;
  orderType: OrderType;
  availableResellablesCount: number;
  isStaleCache: boolean;
  onRefreshCatalog: () => void;
  onQuickAddVariant: (product: ProductResponse, variant: VariantResponse) => void;
  onOpenCustomPizza: (product: ProductResponse, variant: VariantResponse) => void;
  onOpenHalfAndHalf: () => void;
  onOpenResellablePool: () => void;
}

type CategoryTab = 'PIZZAS' | 'BEVERAGES' | 'BOX_EXTRA';

export function ProductGrid({
  catalog,
  orderType,
  availableResellablesCount,
  isStaleCache,
  onRefreshCatalog,
  onQuickAddVariant,
  onOpenCustomPizza,
  onOpenHalfAndHalf,
  onOpenResellablePool,
}: ProductGridProps) {
  const [activeTab, setActiveTab] = useState<CategoryTab>('PIZZAS');

  const activeProducts = useMemo(() => {
    return [...catalog.products]
      .filter((p) => p.is_active)
      .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));
  }, [catalog.products]);

  const pizzas = useMemo(
    () =>
      activeProducts.filter(
        (p) => p.category === 'PIZZA' || p.category === 'CUSTOM_PIZZA',
      ),
    [activeProducts],
  );

  const beverages = useMemo(
    () => activeProducts.filter((p) => p.category === 'BEVERAGE'),
    [activeProducts],
  );

  const boxExtras = useMemo(
    () => activeProducts.filter((p) => p.category === 'BOX_EXTRA'),
    [activeProducts],
  );

  const hasFamiliarPizzas = useMemo(
    () =>
      pizzas.some((p) =>
        p.variants.some((v) => v.is_active && v.size_code === 'FAMILIAR'),
      ),
    [pizzas],
  );

  const hasActiveBoxVariants = useMemo(
    () => boxExtras.some((p) => p.variants.some((v) => v.is_active)),
    [boxExtras],
  );

  const sortVariants = (variants: VariantResponse[]): VariantResponse[] => {
    return [...variants]
      .filter((v) => v.is_active)
      .sort((a, b) => {
        if (!a.size_code || !b.size_code) return 0;
        return SIZE_ORDER.indexOf(a.size_code) - SIZE_ORDER.indexOf(b.size_code);
      });
  };

  return (
    <section aria-label="Carta de productos" className="space-y-3">
      {/* Fast-action bar: Half & Half Familiar, Resellable Pool, Category tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="Categorías de carta"
          className="inline-flex rounded-lg border border-border bg-surface p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'PIZZAS'}
            onClick={() => setActiveTab('PIZZAS')}
            className={`min-h-[40px] rounded-md px-3 text-sm font-medium transition-colors lg:min-h-[32px] ${
              activeTab === 'PIZZAS'
                ? 'bg-primary text-white'
                : 'text-ink-muted hover:text-ink'
            }`}
          >
            Pizzas ({pizzas.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'BEVERAGES'}
            onClick={() => setActiveTab('BEVERAGES')}
            className={`min-h-[40px] rounded-md px-3 text-sm font-medium transition-colors lg:min-h-[32px] ${
              activeTab === 'BEVERAGES'
                ? 'bg-primary text-white'
                : 'text-ink-muted hover:text-ink'
            }`}
          >
            Bebidas ({beverages.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'BOX_EXTRA'}
            onClick={() => setActiveTab('BOX_EXTRA')}
            className={`min-h-[40px] rounded-md px-3 text-sm font-medium transition-colors lg:min-h-[32px] ${
              activeTab === 'BOX_EXTRA'
                ? 'bg-primary text-white'
                : 'text-ink-muted hover:text-ink'
            }`}
          >
            Caja adicional
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={!hasFamiliarPizzas}
            onClick={onOpenHalfAndHalf}
          >
            <Split className="h-4 w-4 text-primary-ink" aria-hidden="true" />
            <span>Mitad y Mitad (Familiar)</span>
          </Button>

          {availableResellablesCount > 0 && (
            <Button
              variant="secondary"
              size="sm"
              onClick={onOpenResellablePool}
              className="border-warning/50 bg-warning-soft text-warning hover:bg-warning-soft/80"
            >
              <Pizza className="h-4 w-4" aria-hidden="true" />
              <span className="tabular-nums">
                Pool disponible: {availableResellablesCount}
              </span>
            </Button>
          )}

          {isStaleCache && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onRefreshCatalog}
              title="Carta cargada desde caché local; pulsa para actualizar"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Caché local</span>
            </Button>
          )}
        </div>
      </div>

      {/* Quick DINE_IN hint for Caja Adicional */}
      {orderType === 'DINE_IN' && activeTab === 'PIZZAS' && hasActiveBoxVariants && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface-muted/60 px-3 py-1.5 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1.5">
            <Package className="h-3.5 w-3.5" aria-hidden="true" />
            En pedidos de <strong>Mesa</strong>, las cajas se cobran aparte desde Caja adicional.
          </span>
          <button
            type="button"
            onClick={() => setActiveTab('BOX_EXTRA')}
            className="font-semibold text-primary-ink underline"
          >
            Agregar caja adicional
          </button>
        </div>
      )}

      {/* Pizzas Grid */}
      {activeTab === 'PIZZAS' && (
        <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {pizzas.map((product) => {
            const variants = sortVariants(product.variants);
            const isCustom = product.category === 'CUSTOM_PIZZA' || product.is_customizable;

            return (
              <Card
                key={product.id}
                className={`flex flex-col justify-between gap-2.5 p-3 ${
                  isCustom ? 'border-primary/40 bg-primary-soft/20' : ''
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold leading-tight text-ink">
                      {product.name}
                    </h2>
                    {isCustom && (
                      <p className="mt-0.5 text-[11px] text-ink-muted">
                        Hasta {product.included_ingredients_limit || 4} ingredientes incluidos
                      </p>
                    )}
                  </div>
                  {isCustom && (
                    <Badge tone="primary">
                      <SlidersHorizontal className="h-3 w-3" aria-hidden="true" />
                      Armar
                    </Badge>
                  )}
                </div>

                {/* Direct 1-click size buttons [P] [M] [F] */}
                <div className="grid grid-cols-3 gap-1.5">
                  {variants.map((variant) => {
                    const sizeCode = variant.size_code as SizeCode | null;
                    const shortLabel = sizeCode ? SIZE_SHORT_LABELS[sizeCode] : 'U';
                    const fullLabel = sizeCode ? SIZE_FULL_LABELS[sizeCode] : 'Única';

                    return (
                      <button
                        key={variant.id}
                        type="button"
                        aria-label={`${product.name} ${fullLabel} S/ ${variant.price}`}
                        onClick={() =>
                          isCustom
                            ? onOpenCustomPizza(product, variant)
                            : onQuickAddVariant(product, variant)
                        }
                        className="flex min-h-[44px] flex-col items-center justify-center rounded-lg border border-border bg-surface-muted/70 px-1.5 py-1 text-center transition-colors hover:border-primary hover:bg-primary-soft hover:text-primary-ink active:scale-[0.98] lg:min-h-[40px]"
                      >
                        <span className="text-xs font-bold leading-none">[{shortLabel}]</span>
                        <span className="mt-1 text-xs font-semibold tabular-nums leading-none">
                          S/ {variant.price}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Beverages Grid */}
      {activeTab === 'BEVERAGES' &&
        (beverages.length === 0 ? (
          <EmptyState
            title="Sin bebidas registradas"
            description="Las bebidas activas del catálogo aparecerán aquí para agregarse con un toque."
          />
        ) : (
          <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {beverages.map((product) => {
              const variant = product.variants.find((v) => v.is_active);
              if (!variant) return null;
              return (
                <button
                  key={product.id}
                  type="button"
                  onClick={() => onQuickAddVariant(product, variant)}
                  className="flex min-h-[56px] items-center justify-between rounded-lg border border-border bg-surface p-3 text-left transition-colors hover:border-primary hover:bg-primary-soft/40"
                >
                  <span className="text-sm font-semibold text-ink">{product.name}</span>
                  <span className="rounded-md bg-surface-muted px-2 py-1 text-sm font-bold tabular-nums text-primary-ink">
                    S/ {variant.price}
                  </span>
                </button>
              );
            })}
          </div>
        ))}

      {/* Box Extra Grid */}
      {activeTab === 'BOX_EXTRA' &&
        (!hasActiveBoxVariants ? (
          <EmptyState
            title="Caja Adicional sin precio activo"
            description="Configura el precio y activa las variantes de Caja Adicional desde Ajustes de catálogo para vender cajas sueltas en mesa."
          />
        ) : (
          <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {boxExtras.map((product) => {
              const variants = sortVariants(product.variants);
              if (variants.length === 0) return null;
              return (
                <Card key={product.id} className="space-y-2.5 p-3">
                  <div>
                    <h2 className="text-sm font-semibold text-ink">{product.name}</h2>
                    <p className="text-xs text-ink-muted">
                      Para ventas en mesa o cajas extra solicitadas por el cliente.
                    </p>
                  </div>
                  <div className="grid grid-cols-3 gap-1.5">
                    {variants.map((variant) => {
                      const sizeCode = variant.size_code as SizeCode | null;
                      return (
                        <button
                          key={variant.id}
                          type="button"
                          onClick={() => onQuickAddVariant(product, variant)}
                          aria-label={`${product.name} ${sizeCode ? SIZE_FULL_LABELS[sizeCode] : ''} S/ ${variant.price}`}
                          className="flex min-h-[44px] flex-col items-center justify-center rounded-lg border border-border bg-surface-muted/70 px-1.5 py-1 text-center transition-colors hover:border-primary hover:bg-primary-soft hover:text-primary-ink lg:min-h-[40px]"
                        >
                          <span className="text-xs font-bold leading-none">
                            [{sizeCode ? SIZE_SHORT_LABELS[sizeCode] : 'U'}]
                          </span>
                          <span className="mt-1 text-xs font-semibold tabular-nums leading-none">
                            S/ {variant.price}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </Card>
              );
            })}
          </div>
        ))}
    </section>
  );
}
