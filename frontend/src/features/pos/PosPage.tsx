import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  DoorOpen,
  Eye,
  Play,
  Printer,
} from 'lucide-react';
import { ApiError } from '../../api/httpClient';
import { ordersApi } from '../../api/ordersApi';
import { resellablesApi } from '../../api/resellablesApi';
import type {
  OrderCreateRequest,
  OrderDetailResponse,
  OrderType,
  OrderWarningCode,
  ProductResponse,
  ResellableItemResponse,
  SizeCode,
  VariantResponse,
} from '../../api/types';
import {
  Badge,
  Button,
  Card,
  ErrorRetryState,
  LoadingState,
} from '../../components/ui';
import { useCatalogCache } from '../../offline/useCatalogCache';
import { useOrderDraftQueue } from '../../offline/useOrderDraftQueue';
import { ThermalPrintRenderer } from '../../printing/ThermalPrintRenderer';
import { useThermalPrint } from '../../printing/useThermalPrint';
import { useRealtimeEvents } from '../../realtime/useRealtimeEvents';
import { useAuth } from '../auth/AuthContext';
import { useStoreStatus } from '../store-status/StoreStatusContext';
import { CheckoutPanel } from './CheckoutPanel';
import { CustomPizzaModal, type CustomPizzaConfirmPayload } from './CustomPizzaModal';
import { HalfAndHalfModal, type HalfAndHalfConfirmPayload } from './HalfAndHalfModal';
import {
  formatOrderNumber,
  SIZE_FULL_LABELS,
  type CartItem,
} from './posTypes';
import { ProductGrid } from './ProductGrid';
import { ResellablePoolDrawer } from './ResellablePoolDrawer';

const WARNING_LABELS: Record<OrderWarningCode, string> = {
  STORE_CLOSED: 'Registrado con tienda cerrada',
  STORE_PAUSED: 'Registrado en Modo Pausa',
  NEGATIVE_STOCK: 'Stock negativo detectado tras el descuento',
};

export function PosPage() {
  const { user, hasRole } = useAuth();
  const { storeStatus, openStore, resumePause, refreshInventorySummary } = useStoreStatus();

  const isWaiter = user?.role === 'WAITER';
  const canOperateStoreAndCash = hasRole(['OWNER', 'ADMIN', 'CASHIER']);

  const {
    catalog,
    loading: catalogLoading,
    error: catalogError,
    isStaleCache,
    refresh: refreshCatalog,
  } = useCatalogCache();

  const {
    pendingDrafts,
    retryingId,
    submitOrder,
    retryDraft,
    discardDraft,
  } = useOrderDraftQueue();

  const {
    activeJob,
    previewOpen,
    printKitchen,
    printCustomer,
    triggerWindowPrint,
    closePreview,
  } = useThermalPrint();

  // Order cart state (default DINE_IN for <= 2 interaction standard flow)
  const [orderType, setOrderType] = useState<OrderType>('DINE_IN');
  const [cartItems, setCartItems] = useState<CartItem[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [lastCreatedOrder, setLastCreatedOrder] = useState<OrderDetailResponse | null>(null);
  const [markingPrinted, setMarkingPrinted] = useState(false);
  const [bannerActionBusy, setBannerActionBusy] = useState(false);
  const [bannerActionError, setBannerActionError] = useState<string | null>(null);

  // Modals state
  const [customTarget, setCustomTarget] = useState<{
    product: ProductResponse;
    variant: VariantResponse;
  } | null>(null);
  const [halfModalOpen, setHalfModalOpen] = useState(false);
  const [poolDrawerOpen, setPoolDrawerOpen] = useState(false);

  // Resellable pool state
  const [resellables, setResellables] = useState<ResellableItemResponse[]>([]);
  const [resellablesLoading, setResellablesLoading] = useState(false);
  const [resellablesError, setResellablesError] = useState<string | null>(null);

  const fetchAvailableResellables = useCallback(async () => {
    setResellablesLoading(true);
    setResellablesError(null);
    try {
      const data = await resellablesApi.listResellables('AVAILABLE');
      setResellables(data);
    } catch (err) {
      console.error('[PosPage] Failed to load available resellables:', err);
      setResellablesError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo consultar el pool de pizzas revendibles.',
      );
    } finally {
      setResellablesLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchAvailableResellables();
  }, [fetchAvailableResellables]);

  useRealtimeEvents(['resellable.updated'], () => {
    void fetchAvailableResellables();
  });

  const selectedResellableIdsInCart = useMemo(
    () =>
      new Set(
        cartItems
          .map((item) => item.resellable_item_id)
          .filter((id): id is string => Boolean(id)),
      ),
    [cartItems],
  );

  // 1st interaction: direct click on [P] [M] [F] adds immediately to cart
  const handleQuickAddVariant = useCallback(
    (product: ProductResponse, variant: VariantResponse) => {
      setSubmitError(null);
      const extraCheesePrice = Number(catalog?.extra_cheese_price ?? '5.00');
      const sizeLabel = variant.size_code ? SIZE_FULL_LABELS[variant.size_code as SizeCode] : '';
      const title = sizeLabel ? `${product.name} (${sizeLabel})` : product.name;

      setCartItems((prev) => {
        const existingIdx = prev.findIndex(
          (item) =>
            item.product_variant_id === variant.id &&
            item.second_product_variant_id === null &&
            item.resellable_item_id === null &&
            item.extra_cheese_qty === 0 &&
            item.custom_base_ingredients.length === 0 &&
            item.extra_ingredients.length === 0,
        );
        if (existingIdx >= 0) {
          return prev.map((item, idx) =>
            idx === existingIdx ? { ...item, quantity: item.quantity + 1 } : item,
          );
        }
        return [
          ...prev,
          {
            localId: `cart-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            product_variant_id: variant.id,
            second_product_variant_id: null,
            resellable_item_id: null,
            resellable_prep_state: null,
            category: product.category,
            size_code: variant.size_code,
            title,
            baseUnitPrice: Number(variant.price),
            quantity: 1,
            extra_cheese_qty: 0,
            extra_cheese_unit_price: extraCheesePrice,
            includeBoxForTakeout: true,
            custom_base_ingredients: [],
            extra_ingredients: [],
          },
        ];
      });
    },
    [catalog?.extra_cheese_price],
  );

  const handleConfirmCustomPizza = (payload: CustomPizzaConfirmPayload) => {
    const extraCheesePrice = Number(catalog?.extra_cheese_price ?? '5.00');
    const sizeLabel = payload.variant.size_code
      ? SIZE_FULL_LABELS[payload.variant.size_code as SizeCode]
      : '';

    setCartItems((prev) => [
      ...prev,
      {
        localId: `cart-custom-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        product_variant_id: payload.variant.id,
        second_product_variant_id: null,
        resellable_item_id: null,
        resellable_prep_state: null,
        category: payload.product.category,
        size_code: payload.variant.size_code,
        title: `${payload.product.name} (${sizeLabel})`,
        baseUnitPrice: Number(payload.variant.price),
        quantity: 1,
        extra_cheese_qty: payload.extraCheeseQty,
        extra_cheese_unit_price: extraCheesePrice,
        includeBoxForTakeout: true,
        custom_base_ingredients: payload.selectedIngredients.map((ing) => ({
          ingredient_id: ing.id,
          half_side: 'FULL',
          name: ing.name,
        })),
        extra_ingredients: [],
      },
    ]);
    setCustomTarget(null);
  };

  const handleConfirmHalfAndHalf = (payload: HalfAndHalfConfirmPayload) => {
    const extraCheesePrice = Number(catalog?.extra_cheese_price ?? '5.00');
    setCartItems((prev) => [
      ...prev,
      {
        localId: `cart-half-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        product_variant_id: payload.first.variant.id,
        second_product_variant_id: payload.second.variant.id,
        resellable_item_id: null,
        resellable_prep_state: null,
        category: payload.first.product.category,
        size_code: 'FAMILIAR',
        title: `Mitad ${payload.first.product.name} / Mitad ${payload.second.product.name} (Familiar)`,
        baseUnitPrice: payload.computedUnitPrice,
        quantity: 1,
        extra_cheese_qty: payload.extraCheeseQty,
        extra_cheese_unit_price: extraCheesePrice,
        includeBoxForTakeout: true,
        custom_base_ingredients: payload.customIngredients.map((c) => ({
          ingredient_id: c.ingredient.id,
          half_side: c.half_side,
          name: c.ingredient.name,
        })),
        extra_ingredients: [],
      },
    ]);
    setHalfModalOpen(false);
  };

  const handleAddResellable = (item: ResellableItemResponse) => {
    const extraCheesePrice = Number(catalog?.extra_cheese_price ?? '5.00');
    // Prefer product_variant_id derived by backend; fallback to matching pizza size variant if null
    let variantId = item.product_variant_id;
    if (!variantId && catalog) {
      for (const product of catalog.products) {
        if (product.category === 'PIZZA' && product.is_active) {
          const match = product.variants.find(
            (v) => v.is_active && v.size_code === item.size_code,
          );
          if (match) {
            variantId = match.id;
            break;
          }
        }
      }
    }

    if (!variantId) {
      setSubmitError('No se encontró una variante activa para esta pizza del pool.');
      return;
    }

    setCartItems((prev) => [
      ...prev,
      {
        localId: `cart-resell-${item.id}`,
        product_variant_id: variantId,
        second_product_variant_id: item.second_product_variant_id,
        resellable_item_id: item.id,
        resellable_prep_state: item.prep_state,
        category: 'PIZZA',
        size_code: item.size_code,
        title: item.item_description_snapshot,
        baseUnitPrice: Number(item.suggested_price),
        quantity: 1,
        extra_cheese_qty: 0,
        extra_cheese_unit_price: extraCheesePrice,
        includeBoxForTakeout: true,
        custom_base_ingredients: [],
        extra_ingredients: [],
      },
    ]);
  };

  const handleOrderSubmit = async (
    payload: OrderCreateRequest,
    summaryLabel: string,
    estimatedTotal: string,
  ) => {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const result = await submitOrder(payload, { summaryLabel, estimatedTotal });
      if (result.ok) {
        setLastCreatedOrder(result.order);
        setCartItems([]);
        void Promise.all([fetchAvailableResellables(), refreshInventorySummary()]);
      } else {
        setSubmitError(result.errorMessage);
        if (result.offlineSaved) {
          // Draft is safely stored in IndexedDB with client_operation_id; clear active cart
          setCartItems([]);
        }
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleRetryDraft = async (clientOperationId: string) => {
    setSubmitError(null);
    const result = await retryDraft(clientOperationId);
    if (result.ok) {
      setLastCreatedOrder(result.order);
      void Promise.all([fetchAvailableResellables(), refreshInventorySummary()]);
    } else {
      setSubmitError(result.errorMessage);
    }
  };

  const handleMarkLastOrderPrinted = async (orderId: string) => {
    setMarkingPrinted(true);
    try {
      const updated = await ordersApi.markPrinted(orderId);
      setLastCreatedOrder((prev) => (prev && prev.id === updated.id ? updated : prev));
    } catch (err) {
      console.error('[PosPage] Failed to mark order printed:', err);
      setSubmitError(
        err instanceof ApiError ? err.message : 'No se pudo marcar el pedido como impreso.',
      );
    } finally {
      setMarkingPrinted(false);
    }
  };

  const handleOpenOrResumeStore = async () => {
    if (!storeStatus) return;
    setBannerActionBusy(true);
    setBannerActionError(null);
    try {
      if (storeStatus.is_paused) {
        await resumePause();
      }
      if (!storeStatus.is_open) {
        await openStore({ opening_cash_amount: storeStatus.suggested_opening_cash });
      }
    } catch (err) {
      console.error('[PosPage] Quick open/resume failed:', err);
      setBannerActionError(
        err instanceof ApiError ? err.message : 'No se pudo abrir o reanudar la tienda.',
      );
    } finally {
      setBannerActionBusy(false);
    }
  };

  const showStoreWarningBanner = Boolean(
    storeStatus && (!storeStatus.is_open || storeStatus.is_paused),
  );

  return (
    <div className="mx-auto max-w-7xl space-y-3">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-ink">Pedidos / POS</h1>
          <p className="text-xs text-ink-muted">
            Toma rápida en 2 toques, Mitad y Mitad Familiar, pool revendible e impresión térmica 58 mm.
          </p>
        </div>
        <Link
          to="/tickets"
          className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-border bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-muted"
        >
          <ClipboardList className="h-4 w-4 text-primary-ink" aria-hidden="true" />
          Ver Tablero #Ticket
        </Link>
      </div>

      {/* Non-blocking warning ribbon when store is closed or in Modo Pausa */}
      {showStoreWarningBanner && storeStatus && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning/40 bg-warning-soft px-3.5 py-2 text-xs text-warning"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              {!storeStatus.is_open && storeStatus.is_paused
                ? 'La tienda está cerrada y en Modo Pausa. Puedes seguir registrando pedidos sin bloqueo.'
                : !storeStatus.is_open
                  ? 'La tienda está cerrada. Puedes seguir registrando pedidos sin bloqueo.'
                  : 'La tienda está en Modo Pausa. Puedes seguir registrando pedidos sin bloqueo.'}
            </span>
          </div>
          {canOperateStoreAndCash && (
            <Button
              variant="secondary"
              size="sm"
              loading={bannerActionBusy}
              onClick={() => void handleOpenOrResumeStore()}
            >
              {storeStatus.is_paused ? (
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <DoorOpen className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              Abrir tienda / Reanudar
            </Button>
          )}
          {bannerActionError && (
            <p className="w-full text-danger">{bannerActionError}</p>
          )}
        </div>
      )}

      {/* Last Created Order Quick Print Ribbon */}
      {lastCreatedOrder && (
        <Card className="border-success/40 bg-success-soft/40 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-success" aria-hidden="true" />
              <span className="text-sm font-semibold text-ink">
                Pedido{' '}
                <span className="font-mono font-extrabold">
                  {formatOrderNumber(lastCreatedOrder.order_number)}
                </span>{' '}
                registrado (S/ {lastCreatedOrder.total_amount})
              </span>
              {!lastCreatedOrder.is_printed && <Badge tone="warning">Sin imprimir</Badge>}
              {lastCreatedOrder.warnings.map((warn) => (
                <Badge key={warn} tone="warning">
                  {WARNING_LABELS[warn]}
                </Badge>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => printKitchen(lastCreatedOrder, { previewOnly: false })}
              >
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                Imprimir Comanda
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => printCustomer(lastCreatedOrder, { previewOnly: false })}
              >
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                Imprimir Nota Cliente
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => printCustomer(lastCreatedOrder, { previewOnly: true })}
              >
                <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                Vista previa 58 mm
              </Button>
              {!lastCreatedOrder.is_printed && (
                <Button
                  variant="ghost"
                  size="sm"
                  loading={markingPrinted}
                  onClick={() => void handleMarkLastOrderPrinted(lastCreatedOrder.id)}
                >
                  Marcar impreso
                </Button>
              )}
            </div>
          </div>
        </Card>
      )}

      {/* Main POS Workspace: 4 Mandatory States */}
      {catalogLoading && !catalog ? (
        <LoadingState label="Cargando carta del POS..." />
      ) : catalogError && !catalog ? (
        <ErrorRetryState
          title="No se pudo cargar la carta"
          message={catalogError}
          onRetry={() => void refreshCatalog()}
        />
      ) : catalog ? (
        <div className="grid gap-4 lg:grid-cols-12 lg:items-start">
          <div className="lg:col-span-7 xl:col-span-8">
            <ProductGrid
              catalog={catalog}
              orderType={orderType}
              availableResellablesCount={resellables.length}
              isStaleCache={isStaleCache}
              onRefreshCatalog={() => void refreshCatalog()}
              onQuickAddVariant={handleQuickAddVariant}
              onOpenCustomPizza={(product, variant) => setCustomTarget({ product, variant })}
              onOpenHalfAndHalf={() => setHalfModalOpen(true)}
              onOpenResellablePool={() => setPoolDrawerOpen(true)}
            />
          </div>

          <div className="lg:sticky lg:top-16 lg:col-span-5 xl:col-span-4">
            <CheckoutPanel
              items={cartItems}
              orderType={orderType}
              isWaiter={isWaiter}
              submitting={submitting}
              submitError={submitError}
              pendingDrafts={pendingDrafts}
              retryingDraftId={retryingId}
              onOrderTypeChange={setOrderType}
              onUpdateItemQty={(localId, delta) =>
                setCartItems((prev) =>
                  prev.map((item) =>
                    item.localId === localId && !item.resellable_item_id
                      ? { ...item, quantity: Math.max(1, item.quantity + delta) }
                      : item,
                  ),
                )
              }
              onUpdateItemExtraCheese={(localId, delta) =>
                setCartItems((prev) =>
                  prev.map((item) =>
                    item.localId === localId
                      ? {
                          ...item,
                          extra_cheese_qty: Math.max(0, item.extra_cheese_qty + delta),
                        }
                      : item,
                  ),
                )
              }
              onToggleItemBox={(localId, includeBox) =>
                setCartItems((prev) =>
                  prev.map((item) =>
                    item.localId === localId
                      ? { ...item, includeBoxForTakeout: includeBox }
                      : item,
                  ),
                )
              }
              onRemoveItem={(localId) =>
                setCartItems((prev) => prev.filter((item) => item.localId !== localId))
              }
              onClearCart={() => setCartItems([])}
              onSubmitOrder={(payload, summary, total) =>
                void handleOrderSubmit(payload, summary, total)
              }
              onRetryDraft={(id) => void handleRetryDraft(id)}
              onDiscardDraft={(id) => void discardDraft(id)}
            />
          </div>
        </div>
      ) : null}

      {/* Modals */}
      {catalog && (
        <>
          <CustomPizzaModal
            open={Boolean(customTarget)}
            product={customTarget?.product ?? null}
            variant={customTarget?.variant ?? null}
            ingredients={catalog.ingredients}
            extraCheesePrice={catalog.extra_cheese_price}
            onClose={() => setCustomTarget(null)}
            onConfirm={handleConfirmCustomPizza}
          />

          <HalfAndHalfModal
            open={halfModalOpen}
            catalog={catalog}
            onClose={() => setHalfModalOpen(false)}
            onConfirm={handleConfirmHalfAndHalf}
          />
        </>
      )}

      <ResellablePoolDrawer
        open={poolDrawerOpen}
        items={resellables}
        loading={resellablesLoading}
        error={resellablesError}
        selectedResellableIdsInCart={selectedResellableIdsInCart}
        canDiscard={canOperateStoreAndCash}
        onClose={() => setPoolDrawerOpen(false)}
        onRefresh={() => void fetchAvailableResellables()}
        onAddResellable={handleAddResellable}
      />

      <ThermalPrintRenderer
        activeJob={activeJob}
        previewOpen={previewOpen}
        onPrintNow={triggerWindowPrint}
        onClosePreview={closePreview}
        onMarkPrinted={(orderId) => void handleMarkLastOrderPrinted(orderId)}
        markingPrinted={markingPrinted}
      />
    </div>
  );
}
