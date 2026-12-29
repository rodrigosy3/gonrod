# Handoff 03 — Backend: Pedidos, Mitad y Mitad, Pool Unitario `resellable_items`, Caja Diaria y Recordatorios

- **Rol asignado:** `backend` (`.agents/roles/backend.md`)
- **Dependencias previas:** `docs/handoffs/01-backend-core-auth-and-store.md`, `docs/handoffs/02-backend-catalog-inventory-and-lookup.md`
- **ADRs aplicables:** `docs/adr/002-tri-channel-auth-rbac-and-audit.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`, `docs/adr/006-realtime-pwa-and-css-thermal-printing.md`

## 1. Objetivo y Alcance
Implementar la migración `0003_orders_resellables_cash_reminders` y los módulos transaccionales de operación diaria: `orders` (modalidades `DINE_IN`, `TAKEOUT`, `PICKUP`, `INTERNAL_CONSUMPTION`, separación de estado operativo y de pago, Mitad y Mitad Familiar, `Personalizada`, descuentos globales, `is_printed`, buscador `#ticket`, anulaciones y pool unitario de pizzas revendibles `resellable_items` sin dependencia circular), `cash` (pagos `ACTIVE | VOIDED`, vueltos por Yape, pagos diferidos/mixtos, verificación y reclasificación Yape, egresos y cuadre diario por `payments.business_date`) y `billing_reminders` (recordatorios de boleta/factura integrados con `LookupService`).

### Archivos dentro de alcance
- `migrations/versions/0003_orders_resellables_cash_reminders.py`
- `backend/app/modules/orders/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`, `ticket_builder.py`)
- `backend/app/modules/inventory/` (extensión limpia para `resellable_items` dentro del dominio de inventario/pedidos)
- `backend/app/modules/cash/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- `backend/app/modules/billing_reminders/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- Registro de routers en `backend/app/main.py`
- `tests/unit/test_orders_and_resellables.py`, `tests/unit/test_cash_reconciliation.py`

---

## 2. Contrato de Base de Datos (Migración `0003_orders_resellables_cash_reminders`)

### 2.1 Tablas `orders`, `order_items`, `order_item_ingredients` y `resellable_items`
- **`orders`:**
  - `id UUID PRIMARY KEY`
  - `order_number INT NOT NULL` *(secuencial `1..N` por cada `business_date`, obtenido bajo bloqueo transaccional)*
  - `client_operation_id UUID NULL UNIQUE` *(idempotencia de borradores IndexedDB)*
  - `business_date DATE NOT NULL`
  - `store_session_id UUID NULL REFERENCES store_sessions(id)` *(nullable porque apertura/cierre y Modo Pausa son no bloqueantes)*
  - `order_type VARCHAR(25) NOT NULL CHECK (order_type IN ('DINE_IN','TAKEOUT','PICKUP','INTERNAL_CONSUMPTION'))`
  - `operational_status VARCHAR(15) NOT NULL CHECK (operational_status IN ('PREPARING','READY','DELIVERED','CANCELLED'))`
  - `payment_status VARCHAR(15) NOT NULL CHECK (payment_status IN ('PENDING','PARTIAL','PAID'))`
  - `customer_name VARCHAR(200) NULL`
  - `customer_dni VARCHAR(15) NULL`
  - `includes_garlic_bread BOOLEAN NOT NULL DEFAULT FALSE`
  - `customer_note TEXT NULL`
  - `subtotal_amount NUMERIC(10,2) NOT NULL CHECK (subtotal_amount >= 0)`
  - `discount_amount NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (discount_amount >= 0 AND discount_amount <= subtotal_amount)`
  - `discount_reason VARCHAR(200) NULL`
  - `total_amount NUMERIC(10,2) NOT NULL CHECK (total_amount >= 0)`
  - `is_printed BOOLEAN NOT NULL DEFAULT FALSE`
  - `source_channel VARCHAR(10) NOT NULL CHECK (source_channel IN ('PWA','MCP'))`
  - `created_by UUID NOT NULL REFERENCES users(id)`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - Restricción: `UNIQUE (business_date, order_number)`.
- **`order_items` (sin FK hacia `resellable_items` para eliminar dependencia circular):**
  - `id UUID PRIMARY KEY`
  - `order_id UUID NOT NULL REFERENCES orders(id)`
  - `product_variant_id UUID NOT NULL REFERENCES product_variants(id)`
  - `second_product_variant_id UUID NULL REFERENCES product_variants(id)` *(Mitad y Mitad: solo permitido si ambas variantes son `FAMILIAR` de categoría `PIZZA`/`CUSTOM_PIZZA`)*
  - `item_name_snapshot VARCHAR(200) NOT NULL`
  - `unit_price_snapshot NUMERIC(10,2) NOT NULL CHECK (unit_price_snapshot >= 0)`
  - `quantity INT NOT NULL CHECK (quantity > 0)`
  - `extra_cheese_qty INT NOT NULL DEFAULT 0 CHECK (extra_cheese_qty >= 0)`
  - `extra_cheese_unit_price NUMERIC(10,2) NOT NULL DEFAULT 5.00 CHECK (extra_cheese_unit_price >= 0)`
  - `deduct_box BOOLEAN NOT NULL DEFAULT FALSE`
  - `line_total NUMERIC(10,2) NOT NULL CHECK (line_total >= 0)`
- **`order_item_ingredients`:**
  - `id UUID PRIMARY KEY`, `order_item_id UUID NOT NULL REFERENCES order_items(id)`, `ingredient_id UUID NOT NULL REFERENCES ingredients(id)`, `selection_type VARCHAR(20) NOT NULL CHECK (selection_type IN ('CUSTOM_BASE','EXTRA_INGREDIENT'))`, `half_side VARCHAR(15) NOT NULL DEFAULT 'FULL' CHECK (half_side IN ('FULL','FIRST_HALF','SECOND_HALF'))`, `quantity INT NOT NULL DEFAULT 1 CHECK (quantity > 0)`, `unit_price_snapshot NUMERIC(10,2) NOT NULL CHECK (unit_price_snapshot >= 0)`.
- **`resellable_items` (1 fila = 1 pizza física exacta):**
  - `id UUID PRIMARY KEY`
  - `source_order_item_id UUID NOT NULL REFERENCES order_items(id)`
  - `resold_order_item_id UUID NULL REFERENCES order_items(id)`
  - `business_date DATE NOT NULL`
  - `size_code VARCHAR(15) NOT NULL CHECK (size_code IN ('PERSONAL','MEDIUM','FAMILIAR'))`
  - `item_description_snapshot VARCHAR(255) NOT NULL`
  - `suggested_price NUMERIC(10,2) NOT NULL CHECK (suggested_price >= 0)`
  - `prep_state VARCHAR(15) NOT NULL CHECK (prep_state IN ('UNBAKED','BAKED'))`
  - `status VARCHAR(15) NOT NULL CHECK (status IN ('AVAILABLE','SOLD','DISCARDED'))`
  - `created_by UUID NOT NULL REFERENCES users(id)`
  - `resolved_by UUID NULL REFERENCES users(id)`
  - `resolved_at TIMESTAMPTZ NULL`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - **Índice único parcial obligatorio:** `CREATE UNIQUE INDEX uq_resellable_items_resold_order_item ON resellable_items (resold_order_item_id) WHERE resold_order_item_id IS NOT NULL;`
  - Check de consistencia: `CHECK ((status = 'SOLD' AND resold_order_item_id IS NOT NULL) OR (status IN ('AVAILABLE','DISCARDED') AND resold_order_item_id IS NULL))`.

### 2.2 Tablas `payments`, `expenses`, `invoice_reminders` y FKs diferidas
- **`payments`:**
  - `id UUID PRIMARY KEY`
  - `order_id UUID NOT NULL REFERENCES orders(id)`
  - `business_date DATE NOT NULL` *(calculado al momento real del cobro)*
  - `payment_method VARCHAR(20) NOT NULL CHECK (payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD'))`
  - `status VARCHAR(15) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','VOIDED'))`
  - `amount NUMERIC(10,2) NOT NULL CHECK (amount > 0)`
  - `cash_received NUMERIC(10,2) NULL`
  - `change_via_yape NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (change_via_yape >= 0)`
  - `verification_status VARCHAR(20) NOT NULL CHECK (verification_status IN ('PENDING','VERIFIED','NOT_APPLICABLE'))`
  - `reclassified_from_method VARCHAR(20) NULL`
  - `verified_by UUID NULL REFERENCES users(id)`
  - `verified_at TIMESTAMPTZ NULL`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - Checks: `CHECK (payment_method = 'CASH' OR (cash_received IS NULL AND change_via_yape = 0))` y `CHECK (cash_received IS NULL OR (cash_received - amount - change_via_yape >= 0))`.
- **`expenses`:**
  - `id UUID PRIMARY KEY`, `business_date DATE NOT NULL`, `category VARCHAR(20) NOT NULL CHECK (category IN ('INGREDIENTS','PACKAGING','UTILITIES','SUPPLIES','OTHER'))`, `description VARCHAR(255) NOT NULL`, `amount NUMERIC(10,2) NOT NULL CHECK (amount > 0)`, `payment_method VARCHAR(20) NOT NULL CHECK (payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD'))`, `source_channel VARCHAR(10) NOT NULL CHECK (source_channel IN ('PWA','MCP'))`, `created_by UUID NOT NULL REFERENCES users(id)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- **`invoice_reminders`:**
  - `id UUID PRIMARY KEY`, `order_id UUID NULL REFERENCES orders(id)`, `business_date DATE NOT NULL`, `document_type VARCHAR(15) NOT NULL CHECK (document_type IN ('BOLETA','FACTURA'))`, `customer_document_number VARCHAR(15) NOT NULL`, `customer_name VARCHAR(255) NOT NULL`, `amount NUMERIC(10,2) NOT NULL CHECK (amount > 0)`, `notes TEXT NULL`, `status VARCHAR(15) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ISSUED','CANCELLED'))`, `created_by UUID NOT NULL REFERENCES users(id)`, `resolved_by UUID NULL REFERENCES users(id)`, `resolved_at TIMESTAMPTZ NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- **FKs diferidas sobre tablas de `0002`:** Agregar `FOREIGN KEY (order_id) REFERENCES orders(id)` en `dough_movements`, `box_movements` e `ingredient_movements`, y `FOREIGN KEY (resellable_item_id) REFERENCES resellable_items(id)` en `waste_logs`.

---

## 3. Reglas de Negocio y Contratos Exactos de API REST

### 3.1 Creación, Reventa, Tickets 58 mm y Anulación de Pedidos
- **`POST /api/v1/orders`** (`OWNER`, `ADMIN`, `CASHIER`, `WAITER`; si incluye `discount_amount > 0`, `order_type == 'INTERNAL_CONSUMPTION'` o `initial_payments` con cobro -> prohibido para `WAITER` con `403`, ya que `WAITER` solo toma pedidos `PENDING` de pago) -> `201 Created`:
  - Entrada JSON:
    ```json
    {
      "client_operation_id": "uuid-opcional",
      "order_type": "DINE_IN | TAKEOUT | PICKUP | INTERNAL_CONSUMPTION",
      "customer_name": null,
      "customer_dni": "12345678",
      "includes_garlic_bread": false,
      "customer_note": "Bien dorada",
      "discount_amount": "0.00",
      "discount_reason": null,
      "items": [
        {
          "product_variant_id": "uuid",
          "second_product_variant_id": null,
          "resellable_item_id": null,
          "quantity": 1,
          "extra_cheese_qty": 0,
          "deduct_box_override": null,
          "custom_base_ingredients": [{"ingredient_id": "uuid", "half_side": "FULL"}],
          "extra_ingredients": [{"ingredient_id": "uuid", "half_side": "FULL", "quantity": 1}]
        }
      ],
      "initial_payments": [
        {
          "payment_method": "CASH",
          "amount": "35.00",
          "cash_received": "50.00",
          "change_via_yape": "15.00",
          "mark_verified": false
        }
      ]
    }
    ```
  - **Reglas transaccionales obligatorias:**
    1. *Idempotencia:* Si `client_operation_id` ya existe en `orders`, devolver `200 OK` con el pedido existente sin volver a descontar stock ni cobrar.
    2. *Autocompletado DNI/RUC:* Si se envía `customer_dni` y `customer_name` viene vacío/`null`, invocar `LookupService.resolve_document` (funciona idéntico tanto desde REST como desde `gonrod-mcp`).
    3. *Mitad y Mitad:* Si `second_product_variant_id != null`, validar que ambas variantes sean pizzas `FAMILIAR` (`422` en caso contrario); fijar `unit_price_snapshot = MAX(v1.price, v2.price)` y descontar **1 masa `FAMILIAR`** y **1 porción estándar de queso `FAMILIAR`**.
    4. *`Personalizada`:* Validar que los ingredientes `CUSTOM_BASE` tengan `is_custom_option == TRUE` y no excedan `4` por pizza (o `2` por mitad si una mitad de Familiar es `Personalizada`).
    5. *Regla de Cajas (`deduct_box`):* Para pizzas en `TAKEOUT` o `PICKUP`, `deduct_box = deduct_box_override if deduct_box_override is not None else True` (movimiento `TAKEOUT_AUTO` a S/ 0); para pizzas en `DINE_IN`, `deduct_box = False`; para ítems `BOX_EXTRA`, `deduct_box = True` fijo (`SOLD_EXTRA` al precio de `product_variants.price`).
    6. *Reventa desde `resellable_items` (`resellable_item_id != null`):* Exigir `quantity == 1` en ese ítem (`422` si `quantity > 1`), bloquear la fila en `resellable_items` (`SELECT ... FOR UPDATE`), verificar `status == 'AVAILABLE'`, crear el `order_item`, actualizar `resellable_items` con `status = 'SOLD', resold_order_item_id = order_item.id, resolved_by = actor.id, resolved_at = NOW()` y **omitir por completo el descuento de masa y de queso base** (descontando caja únicamente si `deduct_box == True`).
    7. *`INTERNAL_CONSUMPTION`:* Fuerza `subtotal_amount = 0.00, discount_amount = 0.00, total_amount = 0.00, payment_status = 'PAID'`, rechaza `initial_payments` no vacíos (`422`), pero **sí** ejecuta descuento normal de masa (`INTERNAL_USE`), queso (`INTERNAL_USE`) y caja si aplica.
    8. *Advertencia contextual no bloqueante:* La respuesta incluye `"warnings": ["STORE_CLOSED" | "STORE_PAUSED" | "NEGATIVE_STOCK"]` según estado actual sin impedir la venta, más estructuras listas para renderizar los 2 tickets 58 mm (`kitchen_ticket` sin precios; `customer_ticket` con `Descuento global: -S/ X.XX` y sello `PAGADO` o `PENDIENTE DE PAGO` + `amount_paid` y `balance_due`).
    9. Emite *post-commit* en `/ws`: `order.created`, `stock.updated`, y si hubo pagos o reventa: `cash.updated` / `resellable.updated`.

- **`GET /api/v1/orders?business_date=YYYY-MM-DD&order_number=12&operational_status=...&payment_status=...&is_printed=...`** -> `200 OK`.
- **`GET /api/v1/orders/{order_id}`** -> `200 OK` (incluye payloads `kitchen_ticket` y `customer_ticket`).
- **`PATCH /api/v1/orders/{order_id}/operational-status`** (todos los roles activos) -> `200 OK`: `{"operational_status": "READY | DELIVERED"}` (rechaza `409` si el pedido está `CANCELLED`). Emite WS `order.updated`.
- **`PATCH /api/v1/orders/{order_id}/mark-printed`** (todos los roles activos) -> `200 OK`: fija `is_printed = true` y emite WS `order.updated`.
- **`POST /api/v1/orders/{order_id}/payments`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created`:
  - Registra pago sobre pedido no cancelado ni `INTERNAL_CONSUMPTION`, imputando `payments.business_date = compute_business_date(NOW())` (criterio de caja real). Recalcula `orders.payment_status` (`PENDING | PARTIAL | PAID`) comparando `SUM(payments.amount WHERE status = 'ACTIVE')` contra `orders.total_amount` (impidiendo sobrepago `> total_amount` con `409`). Emite WS `order.updated` y `cash.updated`.
- **`POST /api/v1/orders/{order_id}/cancel`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`:
  - Entrada:
    ```json
    {
      "reason": "Cliente canceló pedido",
      "pizza_dispositions": [
        {
          "order_item_id": "uuid",
          "unit_index": 0,
          "action": "RETURN_STOCK | RESELLABLE_POOL | WASTE",
          "prep_state": "UNBAKED | BAKED"
        }
      ],
      "return_boxes": true
    }
    ```
  - **Regla de granularidad unitaria:** Por cada `order_item` de tipo pizza con `quantity = N`, `pizza_dispositions` debe especificar exactamente `N` entradas (`unit_index` `0..N-1`).
    - `RETURN_STOCK`: revierte 1 masa al lote más reciente consumido (o incrementa `dough_stocks.current_stock` + `VOID_REVERSAL`) y revierte gramos de queso (`VOID_REVERSAL`), salvo que ese `order_item` ya proviniera de un `resellable_items` (en cuyo caso si vuelve al pool se restaura a `AVAILABLE` o si va a merma pasa a `DISCARDED`, sin inflar stock de masa/queso).
    - `RESELLABLE_POOL`: inserta **1 fila independiente** por unidad en `resellable_items` (`status = 'AVAILABLE'`, `prep_state` requerido).
    - `WASTE`: inserta fila informativa en `waste_logs` sin devolver masa/queso.
  - Marca todos los pagos del pedido como `status = 'VOIDED'`, cambia `operational_status = 'CANCELLED'`, audita `ORDER_CANCELLED` en `audit_logs` y emite WS `order.updated`, `stock.updated`, `cash.updated` y `resellable.updated`.

### 3.2 Pool Revendible, Cuadre Diario, Conciliación Yape, Egresos y Recordatorios
- **`GET /api/v1/resellables?status=AVAILABLE`** -> `200 OK`.
- **`POST /api/v1/resellables/{resellable_id}/discard`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`: `{"reason": "Fin de turno sin venta"}` -> pasa a `DISCARDED`, inserta `waste_logs` (`RESELLABLE_DISCARD`), audita y emite WS `resellable.updated`.
- **`GET /api/v1/cash/daily-summary?business_date=YYYY-MM-DD`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`:
  - **Criterio contable obligatorio (`ADR-004`):**
    - Todos los totales monetarios de ingresos y vueltos Yape consultan `payments` filtrando **`payments.business_date == target_date AND payments.status == 'ACTIVE'`** (excluyendo pedidos `INTERNAL_CONSUMPTION`).
    - Los egresos consultan `expenses` por **`expenses.business_date == target_date`**.
    - `opening_cash_amount` toma la sesión activa o última sesión de `store_sessions` en `target_date` (o `0.00` / `default_opening_cash` informativo indicando si se abrió sesión).
    - Fórmulas exactas:
      - `expected_physical_cash = opening_cash_amount + cash_sales + yape_change_out - cash_expenses`
      - `expected_net_yape = (yape_sales_verified + yape_sales_pending) - yape_change_out - yape_expenses`
    - Incluye `pending_yape_payments` (lista secuencial ordenada por `created_at ASC` con `#order_number`, hora, monto e ítems) y `unpaid_orders` (pedidos con `orders.business_date == target_date`, `operational_status != 'CANCELLED'` y `payment_status IN ('PENDING','PARTIAL')`).
- **`POST /api/v1/cash/payments/{payment_id}/verify-yape`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`:
  - Si el pago `ACTIVE` era `YAPE` en `PENDING`, lo pasa a `VERIFIED`.
  - Si el pago `ACTIVE` era `CASH` con `change_via_yape == 0`, lo reclasifica a `payment_method = 'YAPE'`, `verification_status = 'VERIFIED'`, `reclassified_from_method = 'CASH'`, `cash_received = NULL`. Audita `PAYMENT_YAPE_VERIFIED` / `PAYMENT_RECLASSIFIED` y emite WS `cash.updated` y `order.updated`.
- **`POST /api/v1/cash/payments/{payment_id}/void`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`: marca `status = 'VOIDED'`, recalcula `orders.payment_status`, audita `PAYMENT_VOIDED` y emite WS `cash.updated`.
- **`GET /api/v1/cash/expenses?business_date=YYYY-MM-DD`** y **`POST /api/v1/cash/expenses`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200` / `201`. Emite WS `cash.updated`.
- **`GET /api/v1/billing-reminders?status=PENDING`**, **`POST /api/v1/billing-reminders`**, **`PATCH /api/v1/billing-reminders/{reminder_id}`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200` / `201`. Si al crear se envía `customer_document_number` sin `customer_name`, invoca `LookupService.resolve_document` (usando como respaldo `"CLIENTE " + customer_document_number` si Decolecta no responde y no se envió nombre).

## 4. Criterios de Aceptación Verificables (Checklist QA)
- [ ] No existe FK desde `order_items` hacia `resellable_items`; `resellable_items.resold_order_item_id` impone unicidad parcial cuando no es `NULL`.
- [ ] Anular un ítem de `quantity = 2` enviándolo a `RESELLABLE_POOL` genera 2 filas individuales `AVAILABLE`; revender 1 fila en un pedido nuevo no descuenta masa ni queso y deja la otra fila `AVAILABLE`.
- [ ] Un pedido `PICKUP` creado el día `D` en `payment_status = 'PENDING'` y cobrado el día `D+1` suma su volumen de pizzas en `orders.business_date = D` y suma su dinero en el cuadre de caja de `payments.business_date = D+1`.
- [ ] Un pago en `CASH` por `amount = 35.00` con `cash_received = 50.00` y `change_via_yape = 15.00` incrementa `expected_physical_cash` en `+50.00` (`35 + 15`) y reduce `expected_net_yape` en `-15.00`.
- [ ] Ningún pago con `status = 'VOIDED'`, pedido `INTERNAL_CONSUMPTION` ni fila en `waste_logs` altera `expected_physical_cash`, `expected_net_yape` o `total_net_sales`.
