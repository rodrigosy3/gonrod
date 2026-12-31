import { ApiError } from '../httpClient';
import type {
  CatalogResponse,
  CustomerTicketDTO,
  DocumentLookupResult,
  DocumentType,
  KitchenTicketDTO,
  OrderCancelRequest,
  OrderCreateRequest,
  OrderDetailResponse,
  OrderItemResponse,
  OrderOperationalStatusUpdateRequest,
  OrderPaymentResponse,
  OrderSummaryResponse,
  OrderType,
  PaymentCreateInput,
  PaymentStatus,
  ResellableDiscardRequest,
  ResellableDiscardResponse,
  ResellableItemResponse,
  ResellableStatus,
  SizeCode,
} from '../types';
import { MOCK_USERS } from './mockData';

const ORDER_TYPE_LABELS: Record<OrderType, string> = {
  DINE_IN: 'MESA',
  TAKEOUT: 'PARA LLEVAR',
  PICKUP: 'POR RECOGER',
  INTERNAL_CONSUMPTION: 'CONSUMO PROPIO',
};

const SIZE_LABELS: Record<SizeCode, string> = {
  PERSONAL: 'Personal',
  MEDIUM: 'Mediana',
  FAMILIAR: 'Familiar',
};

const HALF_SIDE_LABELS = {
  FULL: '',
  FIRST_HALF: '1ra mitad',
  SECOND_HALF: '2da mitad',
} as const;

const PREP_STATE_LABELS = {
  UNBAKED: 'Pool sin hornear',
  BAKED: 'Pool horneada',
} as const;

function toMoney(value: number): string {
  return value.toFixed(2);
}

export function createMockCatalog(): CatalogResponse {
  const customNames = [
    'Jamón',
    'Pepperoni',
    'Tocino',
    'Cabanozzi',
    'Pollo',
    'Chorizo',
    'Carne Molida',
    'Salchicha',
    'Piña',
    'Durazno',
    'Champiñones',
    'Aceituna Negra',
    'Pimiento',
    'Cebolla',
    'Tomate',
  ];

  const customIngredients = customNames.map((name, idx) => ({
    id: `ing-custom-${String(idx + 1).padStart(2, '0')}`,
    name,
    is_custom_option: true,
    is_extra_option: true,
    extra_price: '2.00',
    tracks_stock: false,
    stock_unit: 'UNITS' as const,
    current_stock: 0,
    min_stock_alert: 0,
    notify_low_stock: false,
    is_active: true,
    standards: [],
  }));

  const baseTrackedIngredients = [
    {
      id: 'ing-cheese-mozzarella',
      name: 'Queso Mozzarella',
      is_custom_option: false,
      is_extra_option: false,
      extra_price: '5.00',
      tracks_stock: true,
      stock_unit: 'GRAMS' as const,
      current_stock: 2400,
      min_stock_alert: 1500,
      notify_low_stock: true,
      is_active: true,
      standards: [
        { portion_code: 'PERSONAL' as const, standard_qty: 60 },
        { portion_code: 'MEDIUM' as const, standard_qty: 155 },
        { portion_code: 'FAMILIAR' as const, standard_qty: 250 },
        { portion_code: 'EXTRA_PORTION' as const, standard_qty: 60 },
      ],
    },
    {
      id: 'ing-tomato-sauce',
      name: 'Salsa de tomate',
      is_custom_option: false,
      is_extra_option: false,
      extra_price: '0.00',
      tracks_stock: false,
      stock_unit: 'GRAMS' as const,
      current_stock: 0,
      min_stock_alert: 0,
      notify_low_stock: false,
      is_active: true,
      standards: [],
    },
  ];

  const makePizza = (
    slug: string,
    name: string,
    sortOrder: number,
    prices: [string, string, string],
    customizable = false,
  ) => ({
    id: `prod-${slug}`,
    category: (customizable ? 'CUSTOM_PIZZA' : 'PIZZA') as 'PIZZA' | 'CUSTOM_PIZZA',
    name,
    is_customizable: customizable,
    included_ingredients_limit: customizable ? 4 : 0,
    sort_order: sortOrder,
    is_active: true,
    base_ingredient_ids: ['ing-cheese-mozzarella', 'ing-tomato-sauce'],
    variants: [
      { id: `var-${slug}-personal`, size_code: 'PERSONAL' as const, price: prices[0], is_active: true },
      { id: `var-${slug}-medium`, size_code: 'MEDIUM' as const, price: prices[1], is_active: true },
      { id: `var-${slug}-familiar`, size_code: 'FAMILIAR' as const, price: prices[2], is_active: true },
    ],
  });

  return {
    extra_cheese_price: '5.00',
    ingredients: [...customIngredients, ...baseTrackedIngredients],
    products: [
      makePizza('americana', 'Americana', 1, ['14.00', '26.00', '38.00']),
      makePizza('hawaiana', 'Hawaiana', 2, ['15.00', '28.00', '40.00']),
      makePizza('pepperoni', 'Pepperoni', 3, ['15.00', '28.00', '40.00']),
      makePizza('vegetariana', 'Vegetariana', 4, ['15.00', '28.00', '40.00']),
      makePizza('tocino', 'Tocino', 5, ['16.00', '30.00', '42.00']),
      makePizza('suprema', 'Suprema', 6, ['18.00', '34.00', '48.00']),
      makePizza('carnivora', 'Carnívora', 7, ['18.00', '34.00', '48.00']),
      makePizza('cuatro-estaciones', 'Cuatro Estaciones', 8, ['17.00', '32.00', '46.00']),
      makePizza('personalizada', 'Personalizada', 9, ['17.00', '32.00', '45.00'], true),
      {
        id: 'prod-box-extra',
        category: 'BOX_EXTRA',
        name: 'Caja Adicional',
        is_customizable: false,
        included_ingredients_limit: 0,
        sort_order: 20,
        is_active: true,
        base_ingredient_ids: [],
        variants: [
          { id: 'var-box-personal', size_code: 'PERSONAL', price: '1.50', is_active: true },
          { id: 'var-box-medium', size_code: 'MEDIUM', price: '2.00', is_active: true },
          { id: 'var-box-familiar', size_code: 'FAMILIAR', price: '2.50', is_active: true },
        ],
      },
      {
        id: 'prod-inca-kola',
        category: 'BEVERAGE',
        name: 'Inca Kola 1.5L',
        is_customizable: false,
        included_ingredients_limit: 0,
        sort_order: 30,
        is_active: true,
        base_ingredient_ids: [],
        variants: [{ id: 'var-inca-kola', size_code: null, price: '9.00', is_active: true }],
      },
    ],
  };
}

let mockCatalog: CatalogResponse = createMockCatalog();
let mockOrders: OrderDetailResponse[] = [];
let mockResellables: ResellableItemResponse[] = [];
let mockOrderSequence = 0;

export function resetPosMockState(): void {
  mockCatalog = createMockCatalog();
  mockOrders = [];
  mockOrderSequence = 0;
  mockResellables = [
    {
      id: 'resell-mock-1',
      source_order_item_id: 'src-item-1',
      resold_order_item_id: null,
      product_variant_id: 'var-pepperoni-medium',
      second_product_variant_id: null,
      business_date: new Date().toISOString().slice(0, 10),
      size_code: 'MEDIUM',
      item_description_snapshot: 'Pepperoni (Mediana)',
      suggested_price: '28.00',
      prep_state: 'BAKED',
      status: 'AVAILABLE',
      created_by: MOCK_USERS.owner.id,
      resolved_by: null,
      resolved_at: null,
      created_at: new Date().toISOString(),
    },
  ];
}

resetPosMockState();

function buildTicketsForMockOrder(order: OrderSummaryResponse): {
  kitchen_ticket: KitchenTicketDTO;
  customer_ticket: CustomerTicketDTO;
} {
  const formatted = `#${String(order.order_number).padStart(2, '0')}`;
  const isInternal = order.order_type === 'INTERNAL_CONSUMPTION';

  const kitchen_ticket: KitchenTicketDTO = {
    order_number: order.order_number,
    formatted_order_number: formatted,
    business_date: order.business_date,
    created_at: order.created_at,
    order_type: order.order_type,
    order_type_label: ORDER_TYPE_LABELS[order.order_type],
    customer_name: order.customer_name,
    includes_garlic_bread: order.includes_garlic_bread,
    garlic_bread_notice: order.includes_garlic_bread ? 'INCLUYE PAN AL AJO' : null,
    customer_note: order.customer_note,
    lines: order.items.map((item) => {
      const modifiers: string[] = [];
      if (item.resold_prep_state) {
        modifiers.push(PREP_STATE_LABELS[item.resold_prep_state]);
      }
      const customFull = item.ingredients
        .filter((i) => i.selection_type === 'CUSTOM_BASE' && i.half_side === 'FULL')
        .map((i) => i.ingredient_name);
      if (customFull.length > 0) {
        modifiers.push(`Base: ${customFull.join(', ')}`);
      }
      if (item.extra_cheese_qty > 0) {
        modifiers.push(`Queso extra x${item.extra_cheese_qty}`);
      }
      for (const ing of item.ingredients) {
        if (ing.selection_type === 'EXTRA_INGREDIENT') {
          const sideSuffix = ing.half_side !== 'FULL' ? ` (${HALF_SIDE_LABELS[ing.half_side]})` : '';
          modifiers.push(`Extra: ${ing.ingredient_name}${sideSuffix} x${ing.quantity}`);
        }
      }
      return {
        quantity: item.quantity,
        title: item.item_name_snapshot,
        size_code: item.size_code,
        is_half_and_half: item.second_product_variant_id !== null,
        is_resold_pool_item: item.resold_from_resellable_id !== null,
        prep_state: item.resold_prep_state,
        extra_cheese_qty: item.extra_cheese_qty,
        modifiers,
      };
    }),
  };

  const discountVal = Number(order.discount_amount);
  const customer_ticket: CustomerTicketDTO = {
    header_legend: 'NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA',
    order_number: order.order_number,
    formatted_order_number: formatted,
    business_date: order.business_date,
    created_at: order.created_at,
    order_type: order.order_type,
    order_type_label: ORDER_TYPE_LABELS[order.order_type],
    customer_name: order.customer_name,
    customer_dni: order.customer_dni,
    includes_garlic_bread: order.includes_garlic_bread,
    customer_note: order.customer_note,
    lines: order.items.map((item) => {
      const modifiers: string[] = [];
      const customNames = item.ingredients
        .filter((i) => i.selection_type === 'CUSTOM_BASE')
        .map((i) => i.ingredient_name);
      if (customNames.length > 0) {
        modifiers.push(`Ingredientes: ${customNames.join(', ')}`);
      }
      if (item.extra_cheese_qty > 0) {
        const sub = Number(item.extra_cheese_unit_price) * item.extra_cheese_qty;
        modifiers.push(
          `Queso extra x${item.extra_cheese_qty}${isInternal ? '' : ` (+S/ ${toMoney(sub)})`}`,
        );
      }
      for (const ing of item.ingredients) {
        if (ing.selection_type === 'EXTRA_INGREDIENT') {
          const sub = Number(ing.unit_price_snapshot) * ing.quantity;
          modifiers.push(
            `Extra ${ing.ingredient_name} x${ing.quantity}${isInternal ? '' : ` (+S/ ${toMoney(sub)})`}`,
          );
        }
      }
      return {
        quantity: item.quantity,
        description: item.item_name_snapshot,
        unit_price: item.unit_price_snapshot,
        modifiers,
        line_total: item.line_total,
      };
    }),
    subtotal_amount: order.subtotal_amount,
    discount_amount: order.discount_amount,
    discount_line: discountVal > 0 ? `Descuento global: -S/ ${toMoney(discountVal)}` : null,
    discount_reason: order.discount_reason,
    total_amount: order.total_amount,
    payment_status: order.payment_status,
    payment_stamp: order.payment_status === 'PAID' ? 'PAGADO' : 'PENDIENTE DE PAGO',
    amount_paid: order.amount_paid,
    balance_due: order.balance_due,
  };

  return { kitchen_ticket, customer_ticket };
}

export async function mockGetCatalog(): Promise<CatalogResponse> {
  return structuredClone(mockCatalog);
}

export async function mockResolveDocument(
  documentType: DocumentType,
  documentNumber: string,
): Promise<DocumentLookupResult> {
  if (documentType === 'DNI' && documentNumber === '12345678') {
    return {
      document_type: 'DNI',
      document_number: documentNumber,
      display_name: 'MARÍA ELENA QUISPE PAREDES',
      source: 'DECOLECTA',
    };
  }
  if (documentType === 'RUC' && documentNumber === '20100047218') {
    return {
      document_type: 'RUC',
      document_number: documentNumber,
      display_name: 'CORPORACIÓN ALIMENTARIA GONROD S.A.C.',
      source: 'CACHE',
    };
  }
  return {
    document_type: documentType,
    document_number: documentNumber,
    display_name: null,
    source: 'FALLBACK_MANUAL',
  };
}

export async function mockListResellables(
  status?: ResellableStatus,
): Promise<ResellableItemResponse[]> {
  return mockResellables
    .filter((item) => (!status ? true : item.status === status))
    .map((item) => ({ ...item }));
}

export async function mockDiscardResellable(
  resellableId: string,
  payload: ResellableDiscardRequest,
): Promise<ResellableDiscardResponse> {
  const target = mockResellables.find((r) => r.id === resellableId);
  if (!target) {
    throw new ApiError(404, 'NOT_FOUND', 'La pizza revendible no existe.');
  }
  if (!payload.reason.trim()) {
    throw new ApiError(422, 'VALIDATION_ERROR', 'El motivo es obligatorio.');
  }
  target.status = 'DISCARDED';
  target.resolved_at = new Date().toISOString();
  target.resolved_by = MOCK_USERS.owner.id;
  return {
    resellable_item: { ...target },
    waste_log_id: `waste-${Date.now()}`,
  };
}

export async function mockCreateOrder(payload: OrderCreateRequest): Promise<OrderDetailResponse> {
  if (payload.client_operation_id) {
    const existing = mockOrders.find(
      (o) => o.client_operation_id === payload.client_operation_id,
    );
    if (existing) {
      return structuredClone(existing);
    }
  }

  const nowIso = new Date().toISOString();
  const businessDate = nowIso.slice(0, 10);
  const isInternal = payload.order_type === 'INTERNAL_CONSUMPTION';
  mockOrderSequence += 1;

  const variantLookup = new Map(
    mockCatalog.products.flatMap((p) => p.variants.map((v) => [v.id, { product: p, variant: v }])),
  );
  const ingredientLookup = new Map(mockCatalog.ingredients.map((i) => [i.id, i]));

  const resolvedItems: OrderItemResponse[] = payload.items.map((itemIn, idx) => {
    const first = variantLookup.get(itemIn.product_variant_id);
    if (!first) {
      throw new ApiError(404, 'NOT_FOUND', 'Variante no encontrada.');
    }
    const second = itemIn.second_product_variant_id
      ? variantLookup.get(itemIn.second_product_variant_id)
      : undefined;

    const resellable = itemIn.resellable_item_id
      ? mockResellables.find((r) => r.id === itemIn.resellable_item_id)
      : undefined;

    const qty = itemIn.quantity ?? 1;
    const extraCheeseQty = itemIn.extra_cheese_qty ?? 0;

    let itemName = first.product.name;
    let rawUnitPrice = Number(first.variant.price);

    if (resellable) {
      itemName = resellable.item_description_snapshot;
      rawUnitPrice = second
        ? Math.max(Number(first.variant.price), Number(second.variant.price))
        : Number(resellable.suggested_price);
      resellable.status = 'SOLD';
      resellable.resold_order_item_id = `mock-oi-${mockOrderSequence}-${idx}`;
      resellable.resolved_at = nowIso;
    } else if (second) {
      itemName = `Mitad ${first.product.name} / Mitad ${second.product.name} (Familiar)`;
      rawUnitPrice = Math.max(Number(first.variant.price), Number(second.variant.price));
    } else if (first.variant.size_code) {
      itemName = `${first.product.name} (${SIZE_LABELS[first.variant.size_code]})`;
    }

    const unitPrice = isInternal ? 0 : rawUnitPrice;
    const extraCheeseUnit = isInternal ? 0 : Number(mockCatalog.extra_cheese_price);

    const customIngs = (itemIn.custom_base_ingredients ?? []).map((c, cIdx) => {
      const ing = ingredientLookup.get(c.ingredient_id);
      return {
        id: `oi-ing-c-${mockOrderSequence}-${idx}-${cIdx}`,
        ingredient_id: c.ingredient_id,
        ingredient_name: ing?.name ?? 'Ingrediente',
        selection_type: 'CUSTOM_BASE' as const,
        half_side: c.half_side ?? ('FULL' as const),
        quantity: 1,
        unit_price_snapshot: '0.00',
      };
    });

    const extraIngs = (itemIn.extra_ingredients ?? []).map((e, eIdx) => {
      const ing = ingredientLookup.get(e.ingredient_id);
      const price = isInternal ? 0 : Number(ing?.extra_price ?? '2.00');
      return {
        id: `oi-ing-e-${mockOrderSequence}-${idx}-${eIdx}`,
        ingredient_id: e.ingredient_id,
        ingredient_name: ing?.name ?? 'Extra',
        selection_type: 'EXTRA_INGREDIENT' as const,
        half_side: e.half_side ?? ('FULL' as const),
        quantity: e.quantity ?? 1,
        unit_price_snapshot: toMoney(price),
      };
    });

    const extrasPerUnit = extraIngs.reduce(
      (sum, ing) => sum + Number(ing.unit_price_snapshot) * ing.quantity,
      0,
    );
    const lineTotal = (unitPrice + extraCheeseUnit * extraCheeseQty + extrasPerUnit) * qty;

    const isPizza = first.product.category === 'PIZZA' || first.product.category === 'CUSTOM_PIZZA';
    const deductBox =
      first.product.category === 'BOX_EXTRA'
        ? true
        : isPizza && (payload.order_type === 'TAKEOUT' || payload.order_type === 'PICKUP')
          ? itemIn.deduct_box_override !== false
          : false;

    return {
      id: `mock-oi-${mockOrderSequence}-${idx}`,
      product_variant_id: first.variant.id,
      second_product_variant_id: second?.variant.id ?? null,
      product_category: first.product.category,
      size_code: first.variant.size_code,
      item_name_snapshot: itemName,
      unit_price_snapshot: toMoney(unitPrice),
      quantity: qty,
      extra_cheese_qty: extraCheeseQty,
      extra_cheese_unit_price: toMoney(extraCheeseUnit),
      deduct_box: deductBox,
      line_total: toMoney(lineTotal),
      resold_from_resellable_id: resellable?.id ?? null,
      resold_prep_state: resellable?.prep_state ?? null,
      ingredients: [...customIngs, ...extraIngs],
    };
  });

  const subtotal = isInternal
    ? 0
    : resolvedItems.reduce((sum, item) => sum + Number(item.line_total), 0);
  const discount = isInternal ? 0 : Number(payload.discount_amount ?? 0);
  const total = Math.max(0, subtotal - discount);

  const orderId = `mock-order-${mockOrderSequence}-${Date.now()}`;
  const payments: OrderPaymentResponse[] = (payload.initial_payments ?? []).map((p, idx) => ({
    id: `mock-pay-${mockOrderSequence}-${idx}`,
    order_id: orderId,
    business_date: businessDate,
    payment_method: p.payment_method,
    status: 'ACTIVE',
    amount: toMoney(Number(p.amount)),
    cash_received: p.cash_received !== undefined && p.cash_received !== null ? toMoney(Number(p.cash_received)) : null,
    change_via_yape: toMoney(Number(p.change_via_yape ?? 0)),
    verification_status: p.payment_method === 'YAPE' ? (p.mark_verified ? 'VERIFIED' : 'PENDING') : 'NOT_APPLICABLE',
    reclassified_from_method: null,
    verified_by: null,
    verified_at: null,
    created_at: nowIso,
  }));

  const amountPaid = payments.reduce((sum, p) => sum + Number(p.amount), 0);
  const balanceDue = Math.max(0, total - amountPaid);
  const paymentStatus: PaymentStatus =
    isInternal || total <= 0 ? 'PAID' : amountPaid <= 0 ? 'PENDING' : amountPaid < total ? 'PARTIAL' : 'PAID';

  const summary: OrderSummaryResponse = {
    id: orderId,
    order_number: mockOrderSequence,
    client_operation_id: payload.client_operation_id ?? null,
    business_date: businessDate,
    store_session_id: 'cccc3333-3333-4333-8333-333333333333',
    order_type: payload.order_type,
    operational_status: 'PREPARING',
    payment_status: paymentStatus,
    customer_name: payload.customer_name?.trim() || null,
    customer_dni: payload.customer_dni?.trim() || null,
    includes_garlic_bread: Boolean(payload.includes_garlic_bread),
    customer_note: payload.customer_note?.trim() || null,
    subtotal_amount: toMoney(subtotal),
    discount_amount: toMoney(discount),
    discount_reason: isInternal ? null : payload.discount_reason?.trim() || null,
    total_amount: toMoney(total),
    amount_paid: toMoney(amountPaid),
    balance_due: toMoney(balanceDue),
    is_printed: false,
    source_channel: 'PWA',
    created_by: MOCK_USERS.owner.id,
    created_at: nowIso,
    items: resolvedItems,
    payments,
  };

  const detail: OrderDetailResponse = {
    ...summary,
    warnings: [],
    ...buildTicketsForMockOrder(summary),
  };

  mockOrders = [detail, ...mockOrders];
  return structuredClone(detail);
}

export async function mockListOrders(params?: {
  business_date?: string;
  order_number?: number;
  operational_status?: string;
  payment_status?: string;
  is_printed?: boolean;
}): Promise<OrderSummaryResponse[]> {
  return mockOrders
    .filter((o) => {
      if (params?.business_date && o.business_date !== params.business_date) return false;
      if (params?.order_number !== undefined && o.order_number !== params.order_number) return false;
      if (params?.operational_status && o.operational_status !== params.operational_status) return false;
      if (params?.payment_status && o.payment_status !== params.payment_status) return false;
      if (params?.is_printed !== undefined && o.is_printed !== params.is_printed) return false;
      return true;
    })
    .map((o) => structuredClone(o));
}

export async function mockGetOrder(orderId: string): Promise<OrderDetailResponse> {
  const found = mockOrders.find((o) => o.id === orderId);
  if (!found) {
    throw new ApiError(404, 'NOT_FOUND', 'El pedido solicitado no existe.');
  }
  return structuredClone(found);
}

export async function mockUpdateOperationalStatus(
  orderId: string,
  payload: OrderOperationalStatusUpdateRequest,
): Promise<OrderDetailResponse> {
  const found = mockOrders.find((o) => o.id === orderId);
  if (!found) {
    throw new ApiError(404, 'NOT_FOUND', 'El pedido solicitado no existe.');
  }
  found.operational_status = payload.operational_status;
  return structuredClone(found);
}

export async function mockMarkOrderPrinted(orderId: string): Promise<OrderDetailResponse> {
  const found = mockOrders.find((o) => o.id === orderId);
  if (!found) {
    throw new ApiError(404, 'NOT_FOUND', 'El pedido solicitado no existe.');
  }
  found.is_printed = true;
  return structuredClone(found);
}

export async function mockAddOrderPayment(
  orderId: string,
  payload: PaymentCreateInput,
): Promise<OrderDetailResponse> {
  const found = mockOrders.find((o) => o.id === orderId);
  if (!found) {
    throw new ApiError(404, 'NOT_FOUND', 'El pedido solicitado no existe.');
  }
  const nowIso = new Date().toISOString();
  const amount = Number(payload.amount);
  const newPayment: OrderPaymentResponse = {
    id: `mock-pay-${Date.now()}`,
    order_id: orderId,
    business_date: nowIso.slice(0, 10),
    payment_method: payload.payment_method,
    status: 'ACTIVE',
    amount: toMoney(amount),
    cash_received:
      payload.cash_received !== undefined && payload.cash_received !== null
        ? toMoney(Number(payload.cash_received))
        : null,
    change_via_yape: toMoney(Number(payload.change_via_yape ?? 0)),
    verification_status:
      payload.payment_method === 'YAPE'
        ? payload.mark_verified
          ? 'VERIFIED'
          : 'PENDING'
        : 'NOT_APPLICABLE',
    reclassified_from_method: null,
    verified_by: null,
    verified_at: null,
    created_at: nowIso,
  };
  found.payments.push(newPayment);
  const activePaid = found.payments
    .filter((p) => p.status === 'ACTIVE')
    .reduce((sum, p) => sum + Number(p.amount), 0);
  const total = Number(found.total_amount);
  found.amount_paid = toMoney(activePaid);
  found.balance_due = toMoney(Math.max(0, total - activePaid));
  found.payment_status = activePaid >= total ? 'PAID' : 'PARTIAL';
  Object.assign(found, buildTicketsForMockOrder(found));
  return structuredClone(found);
}

export async function mockCancelOrder(
  orderId: string,
  payload: OrderCancelRequest,
): Promise<OrderDetailResponse> {
  const found = mockOrders.find((o) => o.id === orderId);
  if (!found) {
    throw new ApiError(404, 'NOT_FOUND', 'El pedido solicitado no existe.');
  }
  const nowIso = new Date().toISOString();
  for (const disp of payload.pizza_dispositions) {
    if (disp.action === 'RESELLABLE_POOL') {
      const oi = found.items.find((i) => i.id === disp.order_item_id);
      if (oi && oi.size_code) {
        mockResellables.push({
          id: `resell-${Date.now()}-${disp.unit_index}`,
          source_order_item_id: oi.id,
          resold_order_item_id: null,
          product_variant_id: oi.product_variant_id,
          second_product_variant_id: oi.second_product_variant_id,
          business_date: found.business_date,
          size_code: oi.size_code,
          item_description_snapshot: oi.item_name_snapshot,
          suggested_price: oi.unit_price_snapshot,
          prep_state: disp.prep_state ?? 'UNBAKED',
          status: 'AVAILABLE',
          created_by: MOCK_USERS.owner.id,
          resolved_by: null,
          resolved_at: null,
          created_at: nowIso,
        });
      }
    }
  }
  found.operational_status = 'CANCELLED';
  found.payments.forEach((p) => {
    p.status = 'VOIDED';
  });
  found.amount_paid = '0.00';
  found.balance_due = found.total_amount;
  found.payment_status = found.order_type === 'INTERNAL_CONSUMPTION' ? 'PAID' : 'PENDING';
  Object.assign(found, buildTicketsForMockOrder(found));
  return structuredClone(found);
}
