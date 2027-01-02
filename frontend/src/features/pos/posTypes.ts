import type {
  CustomBaseIngredientInput,
  ExtraIngredientInput,
  MoneyString,
  OperationalStatus,
  OrderItemCreateInput,
  OrderType,
  PaymentMethod,
  PaymentStatus,
  PrepState,
  ProductCategory,
  SizeCode,
} from '../../api/types';

export interface CartItem {
  localId: string;
  product_variant_id: string;
  second_product_variant_id: string | null;
  resellable_item_id: string | null;
  resellable_prep_state: PrepState | null;
  category: ProductCategory;
  size_code: SizeCode | null;
  title: string;
  baseUnitPrice: number;
  quantity: number;
  extra_cheese_qty: 0 | 1;
  extra_cheese_unit_price: number;
  includeBoxForTakeout: boolean;
  custom_base_ingredients: Array<CustomBaseIngredientInput & { name: string }>;
  extra_ingredients: Array<ExtraIngredientInput & { name: string; unitPrice: number }>;
}

export const SIZE_SHORT_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'P',
  MEDIUM: 'M',
  FAMILIAR: 'F',
};

export const SIZE_FULL_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

export const SIZE_ORDER: readonly SizeCode[] = ['PERSONAL', 'MEDIUM', 'FAMILIAR'];

export const ORDER_TYPE_UI_LABELS: Record<OrderType, string> = {
  DINE_IN: 'Mesa',
  TAKEOUT: 'Para llevar',
  PICKUP: 'Por recoger',
  INTERNAL_CONSUMPTION: 'Consumo interno',
};

export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  CASH: 'Efectivo',
  YAPE: 'Yape',
  BANK_TRANSFER: 'Transferencia',
  CARD: 'Tarjeta',
};

export const OPERATIONAL_STATUS_LABELS: Record<OperationalStatus, string> = {
  PREPARING: 'En cocina',
  READY: 'Listo',
  DELIVERED: 'Entregado',
  CANCELLED: 'Anulado',
};

export const PAYMENT_STATUS_LABELS: Record<PaymentStatus, string> = {
  PENDING: 'Pendiente',
  PARTIAL: 'Parcial',
  PAID: 'Pagado',
};

export const PREP_STATE_UI_LABELS: Record<PrepState, string> = {
  UNBAKED: 'Sin hornear',
  BAKED: 'Horneada',
};

export function formatMoney(amount: number | string): MoneyString {
  const num = typeof amount === 'number' ? amount : Number(amount);
  if (Number.isNaN(num)) {
    return '0.00';
  }
  return num.toFixed(2);
}

export function formatOrderNumber(orderNumber: number): string {
  return `#${String(orderNumber).padStart(2, '0')}`;
}

export function isPizzaCategory(category: ProductCategory | null | undefined): boolean {
  return category === 'PIZZA' || category === 'CUSTOM_PIZZA';
}

export function computeCartItemUnitTotal(item: CartItem, isInternal: boolean): number {
  if (isInternal) {
    return 0;
  }
  const extrasTotal = item.extra_ingredients.reduce(
    (sum, extra) => sum + extra.unitPrice * (extra.quantity ?? 1),
    0,
  );
  return item.baseUnitPrice + item.extra_cheese_qty * item.extra_cheese_unit_price + extrasTotal;
}

export function computeCartItemLineTotal(item: CartItem, isInternal: boolean): number {
  return computeCartItemUnitTotal(item, isInternal) * item.quantity;
}

export function computeCartSubtotal(items: CartItem[], isInternal: boolean): number {
  if (isInternal) {
    return 0;
  }
  return items.reduce((sum, item) => sum + computeCartItemLineTotal(item, false), 0);
}

export function cartItemToOrderInput(item: CartItem, orderType: OrderType): OrderItemCreateInput {
  const isTakeoutOrPickup = orderType === 'TAKEOUT' || orderType === 'PICKUP';
  const deductBoxOverride =
    isPizzaCategory(item.category) && isTakeoutOrPickup
      ? item.includeBoxForTakeout
        ? null
        : false
      : null;

  return {
    product_variant_id: item.product_variant_id,
    second_product_variant_id: item.second_product_variant_id,
    resellable_item_id: item.resellable_item_id,
    quantity: item.resellable_item_id ? 1 : item.quantity,
    extra_cheese_qty: item.extra_cheese_qty ? 1 : 0,
    deduct_box_override: deductBoxOverride,
    custom_base_ingredients: item.custom_base_ingredients.map((c) => ({
      ingredient_id: c.ingredient_id,
      half_side: c.half_side ?? 'FULL',
    })),
    extra_ingredients: item.extra_ingredients.map((e) => ({
      ingredient_id: e.ingredient_id,
      half_side: e.half_side ?? 'FULL',
      quantity: e.quantity ?? 1,
    })),
  };
}
