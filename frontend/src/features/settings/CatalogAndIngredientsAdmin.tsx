import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { PlusCircle, Save, SlidersHorizontal } from 'lucide-react';
import { catalogApi } from '../../api/catalogApi';
import { ApiError } from '../../api/httpClient';
import type {
  CatalogResponse,
  IngredientResponse,
  PortionCode,
  ProductCategory,
  VariantResponse,
} from '../../api/types';
import {
  Badge,
  Button,
  Card,
  ErrorRetryState,
  LoadingState,
  Modal,
} from '../../components/ui';

const CATEGORY_LABELS: Record<ProductCategory, string> = {
  PIZZA: 'Pizza',
  CUSTOM_PIZZA: 'Personalizada',
  BEVERAGE: 'Bebida',
  BOX_EXTRA: 'Caja adicional',
};

const PORTION_ORDER: PortionCode[] = ['PERSONAL', 'MEDIUM', 'FAMILIAR', 'EXTRA_PORTION'];

const PORTION_LABELS: Record<PortionCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
  EXTRA_PORTION: 'Porción extra',
};

export function CatalogAndIngredientsAdmin() {
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Variant inline edits (price + is_active, supporting Caja Adicional activation)
  const [variantDrafts, setVariantDrafts] = useState<
    Record<string, { price: string; is_active: boolean }>
  >({});
  const [savingVariantId, setSavingVariantId] = useState<string | null>(null);

  // Quick beverage creation
  const [newBevName, setNewBevName] = useState('');
  const [newBevPrice, setNewBevPrice] = useState('');
  const [creatingBev, setCreatingBev] = useState(false);

  // Ingredient standards modal
  const [standardsTarget, setStandardsTarget] = useState<IngredientResponse | null>(null);
  const [standardsDraft, setStandardsDraft] = useState<Record<PortionCode, string>>({
    PERSONAL: '0',
    MEDIUM: '0',
    FAMILIAR: '0',
    EXTRA_PORTION: '0',
  });
  const [savingStandards, setSavingStandards] = useState(false);

  // Quick ingredient creation
  const [newIngName, setNewIngName] = useState('');
  const [newIngExtraPrice, setNewIngExtraPrice] = useState('2.00');
  const [creatingIng, setCreatingIng] = useState(false);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await catalogApi.getCatalog();
      setCatalog(data);
      const drafts: Record<string, { price: string; is_active: boolean }> = {};
      for (const product of data.products) {
        for (const variant of product.variants) {
          drafts[variant.id] = { price: variant.price, is_active: variant.is_active };
        }
      }
      setVariantDrafts(drafts);
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to load catalog:', err);
      setError(
        err instanceof ApiError ? err.message : 'No se pudo cargar el catálogo.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  const handleSaveVariant = async (variant: VariantResponse) => {
    const draft = variantDrafts[variant.id];
    if (!draft) {
      return;
    }
    const parsedPrice = Number(draft.price);
    if (!Number.isFinite(parsedPrice) || parsedPrice < 0) {
      setActionError('Ingresa un precio válido mayor o igual a 0.');
      return;
    }

    setSavingVariantId(variant.id);
    setActionError(null);
    setFeedback(null);
    try {
      await catalogApi.updateVariant(variant.id, {
        price: parsedPrice.toFixed(2),
        is_active: draft.is_active,
      });
      setFeedback('Variante actualizada correctamente.');
      await loadCatalog();
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to update variant:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo actualizar la variante.',
      );
    } finally {
      setSavingVariantId(null);
    }
  };

  const handleCreateBeverage = async (event: FormEvent) => {
    event.preventDefault();
    const parsedPrice = Number(newBevPrice);
    if (!newBevName.trim() || !Number.isFinite(parsedPrice) || parsedPrice < 0) {
      setActionError('Indica nombre y precio válido para la bebida.');
      return;
    }

    setCreatingBev(true);
    setActionError(null);
    setFeedback(null);
    try {
      await catalogApi.createProduct({
        category: 'BEVERAGE',
        name: newBevName.trim(),
        variants: [{ size_code: null, price: parsedPrice.toFixed(2) }],
      });
      setNewBevName('');
      setNewBevPrice('');
      setFeedback('Bebida agregada al catálogo.');
      await loadCatalog();
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to create beverage:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo crear la bebida.',
      );
    } finally {
      setCreatingBev(false);
    }
  };

  const handleToggleIngredientFlag = async (
    ingredient: IngredientResponse,
    patch: Partial<
      Pick<
        IngredientResponse,
        'is_custom_option' | 'is_extra_option' | 'tracks_stock' | 'notify_low_stock'
      >
    >,
  ) => {
    setActionError(null);
    setFeedback(null);
    try {
      await catalogApi.updateIngredient(ingredient.id, patch);
      setFeedback(`Ingrediente "${ingredient.name}" actualizado.`);
      await loadCatalog();
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to update ingredient:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo actualizar el ingrediente.',
      );
    }
  };

  const openStandardsModal = (ingredient: IngredientResponse) => {
    const map: Record<PortionCode, string> = {
      PERSONAL: '0',
      MEDIUM: '0',
      FAMILIAR: '0',
      EXTRA_PORTION: '0',
    };
    for (const std of ingredient.standards) {
      map[std.portion_code] = String(std.standard_qty);
    }
    setStandardsDraft(map);
    setStandardsTarget(ingredient);
  };

  const handleSaveStandards = async (event: FormEvent) => {
    event.preventDefault();
    if (!standardsTarget) {
      return;
    }
    setSavingStandards(true);
    setActionError(null);
    setFeedback(null);
    try {
      await catalogApi.replaceIngredientStandards(standardsTarget.id, {
        standards: PORTION_ORDER.map((portion_code) => ({
          portion_code,
          standard_qty: Math.max(0, Math.trunc(Number(standardsDraft[portion_code]) || 0)),
        })),
      });
      setStandardsTarget(null);
      setFeedback('Estándares de porción guardados.');
      await loadCatalog();
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to save standards:', err);
      setActionError(
        err instanceof ApiError
          ? err.message
          : 'No se pudieron guardar los estándares de porción.',
      );
    } finally {
      setSavingStandards(false);
    }
  };

  const handleCreateIngredient = async (event: FormEvent) => {
    event.preventDefault();
    if (!newIngName.trim()) {
      return;
    }
    setCreatingIng(true);
    setActionError(null);
    setFeedback(null);
    try {
      await catalogApi.createIngredient({
        name: newIngName.trim(),
        is_custom_option: true,
        is_extra_option: true,
        extra_price: Number(newIngExtraPrice || '2').toFixed(2),
      });
      setNewIngName('');
      setNewIngExtraPrice('2.00');
      setFeedback('Ingrediente creado correctamente.');
      await loadCatalog();
    } catch (err) {
      console.error('[CatalogAndIngredientsAdmin] Failed to create ingredient:', err);
      setActionError(
        err instanceof ApiError ? err.message : 'No se pudo crear el ingrediente.',
      );
    } finally {
      setCreatingIng(false);
    }
  };

  if (loading && !catalog) {
    return <LoadingState label="Cargando catálogo e ingredientes..." />;
  }

  if (error && !catalog) {
    return (
      <ErrorRetryState
        title="Error al cargar el catálogo"
        message={error}
        onRetry={() => void loadCatalog()}
      />
    );
  }

  if (!catalog) {
    return null;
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
      {actionError && (
        <p
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {actionError}
        </p>
      )}

      {/* Product variants & pricing (including Caja Adicional activation) */}
      <Card
        title="Precios y variantes de carta"
        description="Única fuente de verdad de precios. Activa y asigna precio a Caja Adicional antes de venderla en POS."
      >
        <div className="space-y-3">
          {catalog.products.map((product) => (
            <div
              key={product.id}
              className="rounded-lg border border-border bg-surface-muted/30 p-3"
            >
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-ink">{product.name}</span>
                <Badge tone={product.category === 'BOX_EXTRA' ? 'warning' : 'neutral'}>
                  {CATEGORY_LABELS[product.category]}
                </Badge>
              </div>

              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {product.variants.map((variant) => {
                  const draft = variantDrafts[variant.id] ?? {
                    price: variant.price,
                    is_active: variant.is_active,
                  };
                  return (
                    <div
                      key={variant.id}
                      className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface p-2"
                    >
                      <span className="w-16 text-xs font-medium text-ink-muted">
                        {variant.size_code ?? 'Única'}
                      </span>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        aria-label={`Precio ${product.name} ${variant.size_code ?? 'Única'}`}
                        value={draft.price}
                        onChange={(e) =>
                          setVariantDrafts((prev) => ({
                            ...prev,
                            [variant.id]: { ...draft, price: e.target.value },
                          }))
                        }
                        className="h-8 w-20 rounded border border-border bg-surface px-2 text-xs tabular-nums text-ink"
                      />
                      <label className="inline-flex items-center gap-1 text-xs text-ink">
                        <input
                          type="checkbox"
                          aria-label={`Activa ${product.name} ${variant.size_code ?? 'Única'}`}
                          checked={draft.is_active}
                          onChange={(e) =>
                            setVariantDrafts((prev) => ({
                              ...prev,
                              [variant.id]: { ...draft, is_active: e.target.checked },
                            }))
                          }
                          className="h-3.5 w-3.5 accent-primary"
                        />
                        Activa
                      </label>
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={savingVariantId === variant.id}
                        onClick={() => void handleSaveVariant(variant)}
                        className="ml-auto"
                      >
                        <Save className="h-3 w-3" aria-hidden="true" />
                      </Button>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>

        {/* Add Beverage */}
        <form
          onSubmit={(e) => void handleCreateBeverage(e)}
          className="mt-4 grid gap-2 border-t border-border pt-3 sm:grid-cols-12"
        >
          <div className="sm:col-span-6">
            <label htmlFor="new-bev-name" className="mb-1 block text-xs font-medium text-ink">
              Agregar bebida nueva
            </label>
            <input
              id="new-bev-name"
              type="text"
              value={newBevName}
              onChange={(e) => setNewBevName(e.target.value)}
              placeholder="Ej. Inca Kola 500 ml"
              maxLength={100}
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink"
            />
          </div>
          <div className="sm:col-span-3">
            <label htmlFor="new-bev-price" className="mb-1 block text-xs font-medium text-ink">
              Precio (S/)
            </label>
            <input
              id="new-bev-price"
              type="number"
              step="0.01"
              min="0"
              value={newBevPrice}
              onChange={(e) => setNewBevPrice(e.target.value)}
              placeholder="4.00"
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink"
            />
          </div>
          <div className="flex items-end sm:col-span-3">
            <Button type="submit" size="sm" loading={creatingBev} className="w-full">
              <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
              Crear bebida
            </Button>
          </div>
        </form>
      </Card>

      {/* Ingredients & Standards */}
      <Card
        title="Ingredientes extensibles y estándares de porción"
        description="Configura qué ingredientes aparecen en Personalizada, extras o llevan control de stock en gramos/unidades."
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border text-ink-muted">
                <th className="py-2 pr-2 font-semibold">Ingrediente</th>
                <th className="py-2 px-2 font-semibold">Personalizada</th>
                <th className="py-2 px-2 font-semibold">Extra</th>
                <th className="py-2 px-2 font-semibold">Rastrea stock</th>
                <th className="py-2 px-2 font-semibold">Alerta baja</th>
                <th className="py-2 pl-2 text-right font-semibold">Estándares</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {catalog.ingredients.map((ing) => (
                <tr key={ing.id}>
                  <td className="py-2 pr-2 font-medium text-ink">
                    {ing.name}
                    <span className="ml-1.5 text-ink-muted tabular-nums">
                      (S/ {ing.extra_price})
                    </span>
                  </td>
                  <td className="py-2 px-2">
                    <input
                      type="checkbox"
                      aria-label={`${ing.name} opción personalizada`}
                      checked={ing.is_custom_option}
                      onChange={(e) =>
                        void handleToggleIngredientFlag(ing, {
                          is_custom_option: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </td>
                  <td className="py-2 px-2">
                    <input
                      type="checkbox"
                      aria-label={`${ing.name} opción extra`}
                      checked={ing.is_extra_option}
                      onChange={(e) =>
                        void handleToggleIngredientFlag(ing, {
                          is_extra_option: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </td>
                  <td className="py-2 px-2">
                    <input
                      type="checkbox"
                      aria-label={`${ing.name} rastrea stock`}
                      checked={ing.tracks_stock}
                      onChange={(e) =>
                        void handleToggleIngredientFlag(ing, {
                          tracks_stock: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </td>
                  <td className="py-2 px-2">
                    <input
                      type="checkbox"
                      aria-label={`${ing.name} alerta stock bajo`}
                      checked={ing.notify_low_stock}
                      onChange={(e) =>
                        void handleToggleIngredientFlag(ing, {
                          notify_low_stock: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </td>
                  <td className="py-2 pl-2 text-right">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => openStandardsModal(ing)}
                    >
                      <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                      Porciones
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <form
          onSubmit={(e) => void handleCreateIngredient(e)}
          className="mt-4 grid gap-2 border-t border-border pt-3 sm:grid-cols-12"
        >
          <div className="sm:col-span-6">
            <label htmlFor="new-ing-name" className="mb-1 block text-xs font-medium text-ink">
              Nuevo ingrediente
            </label>
            <input
              id="new-ing-name"
              type="text"
              value={newIngName}
              onChange={(e) => setNewIngName(e.target.value)}
              placeholder="Ej. Rúcula fresca"
              maxLength={80}
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm text-ink"
            />
          </div>
          <div className="sm:col-span-3">
            <label htmlFor="new-ing-price" className="mb-1 block text-xs font-medium text-ink">
              Precio extra (S/)
            </label>
            <input
              id="new-ing-price"
              type="number"
              step="0.01"
              min="0"
              value={newIngExtraPrice}
              onChange={(e) => setNewIngExtraPrice(e.target.value)}
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink"
            />
          </div>
          <div className="flex items-end sm:col-span-3">
            <Button type="submit" size="sm" loading={creatingIng} className="w-full">
              <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
              Crear ingrediente
            </Button>
          </div>
        </form>
      </Card>

      <Modal
        open={standardsTarget !== null}
        onClose={() => setStandardsTarget(null)}
        title={
          standardsTarget
            ? `Estándares de consumo — ${standardsTarget.name}`
            : 'Estándares de consumo'
        }
        description={
          standardsTarget
            ? `Unidad de stock: ${standardsTarget.stock_unit === 'GRAMS' ? 'Gramos (g)' : 'Unidades (u.)'}`
            : undefined
        }
      >
        <form onSubmit={(e) => void handleSaveStandards(e)} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            {PORTION_ORDER.map((portion) => (
              <div key={portion}>
                <label
                  htmlFor={`std-${portion}`}
                  className="mb-1 block text-xs font-medium text-ink"
                >
                  {PORTION_LABELS[portion]}
                </label>
                <input
                  id={`std-${portion}`}
                  type="number"
                  min="0"
                  step="1"
                  value={standardsDraft[portion]}
                  onChange={(e) =>
                    setStandardsDraft((prev) => ({
                      ...prev,
                      [portion]: e.target.value,
                    }))
                  }
                  className="h-10 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums text-ink lg:h-9"
                />
              </div>
            ))}
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setStandardsTarget(null)}
            >
              Cancelar
            </Button>
            <Button type="submit" loading={savingStandards}>
              Guardar estándares
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
