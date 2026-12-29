# Handoff 02 — Backend: Catálogo Normalizado, Inventario FIFO/Queso/Cajas, Mermas y Proxy Decolecta

- **Rol asignado:** `backend` (`.agents/roles/backend.md`)
- **Dependencias previas:** `docs/handoffs/01-backend-core-auth-and-store.md`
- **ADRs aplicables:** `docs/adr/001-modular-monolith-single-worker.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`

## 1. Objetivo y Alcance
Implementar la migración `0002_catalog_inventory_lookup` (con datos semilla reales de la pizzería `gonrod`), el catálogo normalizado (variedades, tamaños, precios en `product_variants` como única fuente de verdad, 15 ingredientes personalizables y recetas base), el motor de inventario no bloqueante (lotes FIFO de masas con absorción de déficit e inserción directa en `DEPLETED`, extensión auditada de vencimiento, cajas de pizza, inventario extensible de ingredientes en gramos enteros iniciando por queso y log informativo de mermas `waste_logs`) y el módulo `lookup` (proxy HTTP hacia API Decolecta con caché en PostgreSQL y *fallback* manual, reutilizable desde REST y desde servicios invocados por `gonrod-mcp`).

### Archivos dentro de alcance
- `.env.example` (sección `DECOLECTA` con `DECOLECTA_API_BASE_URL`, `DECOLECTA_API_TOKEN`, `DECOLECTA_TIMEOUT_SECONDS=3.5`, `DOCUMENT_CACHE_TTL_DAYS=90`)
- `migrations/versions/0002_catalog_inventory_lookup.py`
- `backend/app/modules/catalog/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- `backend/app/modules/inventory/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- `backend/app/modules/lookup/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- Registro de routers en `backend/app/main.py`
- `tests/unit/test_fifo_dough_batches.py`, `tests/unit/test_ingredient_cheese_stock.py`, `tests/unit/test_lookup_decolecta.py`

---

## 2. Contrato de Base de Datos (Migración `0002_catalog_inventory_lookup`)

### 2.1 Masas y Cajas (`dough_stocks`, `dough_batches`, `dough_movements`, `box_stocks`, `box_movements`)
- **`dough_stocks`:**
  - `id UUID PRIMARY KEY`
  - `size_code VARCHAR(15) NOT NULL UNIQUE CHECK (size_code IN ('PERSONAL','MEDIUM','FAMILIAR'))`
  - `name VARCHAR(60) NOT NULL`
  - `slices_count INT NOT NULL CHECK (slices_count IN (4, 6, 8))`
  - `current_stock INT NOT NULL DEFAULT 0` *(admite valores negativos; sin `CHECK >= 0`)*
  - `min_stock_alert INT NOT NULL DEFAULT 5 CHECK (min_stock_alert >= 0)`
- **`dough_batches`:**
  - `id UUID PRIMARY KEY`
  - `dough_stock_id UUID NOT NULL REFERENCES dough_stocks(id)`
  - `produced_date DATE NOT NULL`
  - `original_expires_at DATE NOT NULL`
  - `expires_at DATE NOT NULL`
  - `initial_qty INT NOT NULL CHECK (initial_qty > 0)`
  - `remaining_qty INT NOT NULL CHECK (remaining_qty >= 0 AND remaining_qty <= initial_qty)`
  - `status VARCHAR(15) NOT NULL CHECK (status IN ('ACTIVE','DEPLETED','DISCARDED'))`
  - `created_by UUID NOT NULL REFERENCES users(id)`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - Índice FIFO: `CREATE INDEX ix_dough_batches_fifo ON dough_batches (dough_stock_id, produced_date ASC, created_at ASC) WHERE status = 'ACTIVE';`
- **`dough_movements`:**
  - `id UUID PRIMARY KEY`, `dough_stock_id UUID NOT NULL REFERENCES dough_stocks(id)`, `dough_batch_id UUID NULL REFERENCES dough_batches(id)`, `order_id UUID NULL` *(FK hacia `orders` se añade en migración `0003`)*, `movement_type VARCHAR(25) NOT NULL CHECK (movement_type IN ('PRODUCTION','SALE_FIFO','INTERNAL_USE','WASTE_DISCARD','VOID_REVERSAL','EXPIRY_EXTENDED','ADJUSTMENT'))`, `quantity_delta INT NOT NULL`, `notes TEXT NULL`, `created_by UUID NOT NULL REFERENCES users(id)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- **`box_stocks`:**
  - `id UUID PRIMARY KEY`
  - `size_code VARCHAR(15) NOT NULL UNIQUE CHECK (size_code IN ('PERSONAL','MEDIUM','FAMILIAR'))`
  - `name VARCHAR(60) NOT NULL`
  - `current_stock INT NOT NULL DEFAULT 0` *(admite negativo; prohibido incluir columna `extra_sale_price`)*
  - `min_stock_alert INT NOT NULL DEFAULT 20 CHECK (min_stock_alert >= 0)`
- **`box_movements`:**
  - `id UUID PRIMARY KEY`, `box_stock_id UUID NOT NULL REFERENCES box_stocks(id)`, `order_id UUID NULL` *(FK en `0003`)*, `movement_type VARCHAR(25) NOT NULL CHECK (movement_type IN ('RESTOCK','TAKEOUT_AUTO','SOLD_EXTRA','DAMAGED','VOID_REVERSAL','ADJUSTMENT'))`, `quantity_delta INT NOT NULL`, `notes TEXT NULL`, `created_by UUID NOT NULL REFERENCES users(id)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.

### 2.2 Catálogo e Inventario Extensible de Ingredientes (`products`, `product_variants`, `ingredients`, `ingredient_size_standards`, `ingredient_movements`, `pizza_ingredients`)
- **`products`:**
  - `id UUID PRIMARY KEY`, `category VARCHAR(20) NOT NULL CHECK (category IN ('PIZZA','CUSTOM_PIZZA','BEVERAGE','BOX_EXTRA'))`, `name VARCHAR(100) NOT NULL UNIQUE`, `is_customizable BOOLEAN NOT NULL DEFAULT FALSE`, `included_ingredients_limit INT NOT NULL DEFAULT 0`, `sort_order INT NOT NULL DEFAULT 0`, `is_active BOOLEAN NOT NULL DEFAULT TRUE`.
- **`product_variants`:**
  - `id UUID PRIMARY KEY`, `product_id UUID NOT NULL REFERENCES products(id)`, `size_code VARCHAR(15) NULL CHECK (size_code IN ('PERSONAL','MEDIUM','FAMILIAR'))`, `dough_stock_id UUID NULL REFERENCES dough_stocks(id)`, `box_stock_id UUID NULL REFERENCES box_stocks(id)`, `price NUMERIC(10,2) NOT NULL CHECK (price >= 0)`, `is_active BOOLEAN NOT NULL DEFAULT TRUE`.
  - Restricción: `CREATE UNIQUE INDEX uq_product_variants_prod_size ON product_variants (product_id, COALESCE(size_code, 'NONE'));`.
- **`ingredients`:**
  - `id UUID PRIMARY KEY`
  - `name VARCHAR(80) NOT NULL UNIQUE`
  - `is_custom_option BOOLEAN NOT NULL DEFAULT FALSE` *(exactamente `TRUE` para las 15 opciones elegibles en `Personalizada`; `FALSE` para salsa de tomate, sal, leche condensada, etc.)*
  - `is_extra_option BOOLEAN NOT NULL DEFAULT FALSE`
  - `extra_price NUMERIC(10,2) NOT NULL DEFAULT 2.00 CHECK (extra_price >= 0)`
  - `tracks_stock BOOLEAN NOT NULL DEFAULT FALSE` *(`TRUE` inicial para Queso Mozzarella)*
  - `stock_unit VARCHAR(15) NOT NULL DEFAULT 'GRAMS' CHECK (stock_unit IN ('GRAMS','UNITS'))`
  - `current_stock INT NOT NULL DEFAULT 0` *(gramos/unidades enteras; permite negativo no bloqueante)*
  - `min_stock_alert INT NOT NULL DEFAULT 0 CHECK (min_stock_alert >= 0)`
  - `notify_low_stock BOOLEAN NOT NULL DEFAULT FALSE`
  - `is_active BOOLEAN NOT NULL DEFAULT TRUE`
- **`ingredient_size_standards`:**
  - `id UUID PRIMARY KEY`
  - `ingredient_id UUID NOT NULL REFERENCES ingredients(id)`
  - `portion_code VARCHAR(20) NOT NULL CHECK (portion_code IN ('PERSONAL','MEDIUM','FAMILIAR','EXTRA_PORTION'))`
  - `standard_qty INT NOT NULL CHECK (standard_qty >= 0)`
  - **Restricción única obligatoria:** `CONSTRAINT uq_ingredient_size_standards_ing_portion UNIQUE (ingredient_id, portion_code)`
- **`ingredient_movements`:**
  - `id UUID PRIMARY KEY`, `ingredient_id UUID NOT NULL REFERENCES ingredients(id)`, `order_id UUID NULL` *(FK en `0003`)*, `movement_type VARCHAR(25) NOT NULL CHECK (movement_type IN ('PURCHASE_MOLD','SALE_AUTO','INTERNAL_USE','RECONCILIATION','WASTE','VOID_REVERSAL'))`, `quantity_delta INT NOT NULL`, `notes TEXT NULL`, `created_by UUID NOT NULL REFERENCES users(id)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- **`pizza_ingredients`:**
  - `product_id UUID NOT NULL REFERENCES products(id)`, `ingredient_id UUID NOT NULL REFERENCES ingredients(id)`, `PRIMARY KEY (product_id, ingredient_id)`.

### 2.3 Mermas y Caché Decolecta (`waste_logs`, `document_lookups`)
- **`waste_logs`:**
  - `id UUID PRIMARY KEY`, `business_date DATE NOT NULL`, `waste_type VARCHAR(25) NOT NULL CHECK (waste_type IN ('DOUGH_EXPIRED','DOUGH_DAMAGED','BOX_DAMAGED','INGREDIENT_SPOILED','RESELLABLE_DISCARD','OTHER'))`, `dough_batch_id UUID NULL REFERENCES dough_batches(id)`, `box_stock_id UUID NULL REFERENCES box_stocks(id)`, `ingredient_id UUID NULL REFERENCES ingredients(id)`, `resellable_item_id UUID NULL` *(FK en `0003`)*, `quantity NUMERIC(10,2) NOT NULL CHECK (quantity > 0)`, `estimated_cost NUMERIC(10,2) NULL CHECK (estimated_cost IS NULL OR estimated_cost >= 0)`, `reason TEXT NOT NULL`, `source_channel VARCHAR(10) NOT NULL CHECK (source_channel IN ('PWA','MCP'))`, `created_by UUID NOT NULL REFERENCES users(id)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- **`document_lookups`:**
  - `id UUID PRIMARY KEY`
  - `document_type VARCHAR(10) NOT NULL CHECK (document_type IN ('DNI','RUC'))`
  - `document_number VARCHAR(15) NOT NULL`
  - `display_name VARCHAR(255) NOT NULL`
  - `raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb`
  - `fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `expires_at TIMESTAMPTZ NOT NULL`
  - **Restricción única obligatoria:** `CONSTRAINT uq_document_lookups_type_number UNIQUE (document_type, document_number)`

### 2.4 Datos Semilla Deterministas en Migración `0002`
Insertar de forma idempotente:
1. `dough_stocks` y `box_stocks`: `PERSONAL` (4 porciones), `MEDIUM` (6 porciones), `FAMILIAR` (8 porciones).
2. `ingredients`: Queso Mozzarella (`tracks_stock=TRUE`, `stock_unit='GRAMS'`, `min_stock_alert=1500`, `notify_low_stock=TRUE`, estándares `PERSONAL=60`, `MEDIUM=155`, `FAMILIAR=250`, `EXTRA_PORTION=60`), Salsa de Tomate (`is_custom_option=FALSE`, `is_extra_option=FALSE`) + las 15 opciones seleccionables de `Personalizada` (`is_custom_option=TRUE`, `is_extra_option=TRUE`, `extra_price=2.00`).
3. `products` + `product_variants`: Las 9 variedades fijas (`De la Casa`, `Americana`, `Hawaiana`, `Pepperoni`, `Mediterráneo`, `Tocino Funghi`, `Vegetariana`, `Margarita`, `Cusqueña`), `Personalizada` (`category='CUSTOM_PIZZA'`, `is_customizable=TRUE`, `included_ingredients_limit=4`), `Caja Adicional` (`category='BOX_EXTRA'` en los 3 tamaños vinculada a `box_stock_id`) y bebidas iniciales editables desde Ajustes/Catálogo.

---

## 3. Reglas de Negocio Transaccionales y Métodos de Servicio Internos

### 3.1 Motor FIFO y Absorción de Déficit (`InventoryService`)
1. **`consume_dough_fifo(session, dough_stock_id, qty, order_id, movement_type, actor)`:**
   - Bloquea `dough_stocks` (`SELECT ... FOR UPDATE`) y obtiene lotes `ACTIVE` ordenados por `produced_date ASC, created_at ASC FOR UPDATE`.
   - Descuenta secuencialmente de los lotes `ACTIVE`; cuando un lote llega a `remaining_qty == 0`, pasa a `status = 'DEPLETED'` y registra una fila en `dough_movements` apuntando a ese `dough_batch_id`.
   - Si tras agotar todos los lotes `ACTIVE` aún resta `deficit > 0`, **no lanza error**: registra una fila en `dough_movements` con `dough_batch_id = NULL` por `-deficit` y reduce `dough_stocks.current_stock` al valor negativo resultante.
2. **`register_dough_batch(session, size_code, produced_date, initial_qty, actor, source_channel)`:**
   - Bloquea `dough_stocks` `FOR UPDATE` y lee `dough_shelf_life_days` de `business_settings`.
   - Calcula `expires_at = original_expires_at = produced_date + timedelta(days=dough_shelf_life_days)`.
   - Si `current_stock < 0`, absorbe el déficit: `absorbed = min(initial_qty, abs(current_stock))`, `remaining_qty = initial_qty - absorbed`.
   - **Regla estricta de estado inicial:** Si `remaining_qty == 0`, el lote se inserta directamente con `status = 'DEPLETED'`; si `remaining_qty > 0`, con `status = 'ACTIVE'`.
   - Actualiza `dough_stocks.current_stock = current_stock + initial_qty`, inserta `dough_movements` (`PRODUCTION`, `+initial_qty`), audita en `audit_logs` y emite WS `stock.updated`.
3. **Resolución de lotes vencidos:** Ningún proceso descuenta lotes vencidos de forma automática. Un lote con `status = 'ACTIVE' AND remaining_qty > 0 AND expires_at < current_business_date` aparece marcado con alerta `is_expired_pending_review = true` hasta que se ejecute:
   - `extend_dough_batch`: actualiza `expires_at = new_expires_at` (`new_expires_at >= current_business_date`), conserva intacto `original_expires_at`, registra `EXPIRY_EXTENDED` (`quantity_delta = 0`) en `dough_movements` y en `audit_logs`.
   - `discard_dough_batch`: fija `status = 'DISCARDED'`, resta `remaining_qty` de `dough_stocks.current_stock`, pone `remaining_qty = 0`, inserta `WASTE_DISCARD` en `dough_movements`, inserta fila en `waste_logs` (`DOUGH_EXPIRED` o `DOUGH_DAMAGED`) y audita en `audit_logs`.

### 3.2 Consumo, Moldes y Reconciliación de Ingredientes (Queso)
- `consume_tracked_ingredients_for_pizza(session, size_code, extra_cheese_qty, extra_ingredient_ids, order_id, movement_type, actor)`:
  - Consulta todo ingrediente con `tracks_stock = TRUE` que participe por tamaño estándar (`portion_code = size_code`, ej. Queso `60/155/250 g`), más `extra_cheese_qty * standard_qty('EXTRA_PORTION')`, y descuenta `current_stock` sin bloquear si baja de `0`, registrando `ingredient_movements`.
- `register_ingredient_molds(ingredient_id, mold_weights_grams: list[int], notes)`: suma los pesos individuales (validando cada molde `> 0`), incrementa `current_stock`, guarda el desglose de moldes en `notes` de `ingredient_movements` (`PURCHASE_MOLD`), audita y emite WS `stock.updated`.
- `reconcile_ingredient_stock(ingredient_id, counted_stock: int, notes)`: calcula `delta = counted_stock - current_stock`, fija `current_stock = counted_stock`, registra `RECONCILIATION` con `delta` (incluso si `0` para constancia de conteo físico), audita en `audit_logs` y emite WS `stock.updated`.

### 3.3 `LookupService` (Proxy Decolecta Compartido entre REST y MCP)
- Método público `LookupService.resolve_document(session, document_type, document_number) -> DocumentLookupResult`:
  1. Valida formato (`DNI`: 8 dígitos numéricos; `RUC`: 11 dígitos numéricos; formato inválido -> `422 VALIDATION_ERROR`).
  2. Busca en `document_lookups` por `(document_type, document_number)` con `expires_at > NOW()`; si existe, retorna `source = 'CACHE'`.
  3. Si no existe o expiró y `DECOLECTA_API_TOKEN` está configurado, consulta Decolecta con `httpx.AsyncClient(timeout=settings.decolecta_timeout_seconds)`. Si responde `200`, hace `UPSERT` (`ON CONFLICT (document_type, document_number) DO UPDATE`) y retorna `source = 'DECOLECTA'`.
  4. Si Decolecta falla, expira el timeout (3.5 s) o no hay token configurado, registra el error detallado en `stdout`/`stderr` y retorna `DocumentLookupResult(display_name=None, source='FALLBACK_MANUAL')` **sin lanzar excepción bloqueante** (lectura externa no crítica según `AGENTS.md` Sec. 6).
  - Este mismo método será invocado directamente en Python por `OrderService`, `BillingReminderService` y `gonrod-mcp`.

---

## 4. Contratos Exactos de Endpoints REST

- **`GET /api/v1/catalog`** (todo rol activo) -> `200 OK`: catálogo completo (`products` con `variants` y `base_ingredient_ids`, `ingredients` con flags `is_custom_option`, `is_extra_option`, `extra_price`, y precio de `extra_cheese_price = 5.00`).
- **`POST /api/v1/catalog/products`**, **`PATCH /api/v1/catalog/products/{product_id}`**, **`PATCH /api/v1/catalog/variants/{variant_id}`** (`OWNER`, `ADMIN`) -> `201`/`200`. Audita cambios de precio en `audit_logs`.
- **`GET /api/v1/catalog/ingredients`**, **`POST /api/v1/catalog/ingredients`**, **`PATCH /api/v1/catalog/ingredients/{ingredient_id}`**, **`PUT /api/v1/catalog/ingredients/{ingredient_id}/standards`** (`OWNER`, `ADMIN`) -> `200`/`201`.
- **`GET /api/v1/inventory/summary`** (todo rol activo) -> `200 OK`:
  ```json
  {
    "badges": {
      "has_negative_stock": false,
      "has_expired_dough_batches": false,
      "has_low_stock": false
    },
    "dough_stocks": [
      {
        "id": "uuid",
        "size_code": "FAMILIAR",
        "current_stock": 12,
        "min_stock_alert": 5,
        "active_batches": [
          {
            "id": "uuid",
            "produced_date": "2026-12-27",
            "original_expires_at": "2026-12-30",
            "expires_at": "2026-12-30",
            "initial_qty": 15,
            "remaining_qty": 12,
            "is_expired_pending_review": false
          }
        ]
      }
    ],
    "box_stocks": [{"id": "uuid", "size_code": "FAMILIAR", "current_stock": 45, "min_stock_alert": 20}],
    "tracked_ingredients": [{"id": "uuid", "name": "Queso Mozzarella", "stock_unit": "GRAMS", "current_stock": 4800, "min_stock_alert": 1500}]
  }
  ```
- **`POST /api/v1/inventory/dough-batches`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created`: `{"size_code": "FAMILIAR", "produced_date": "2026-12-28", "initial_qty": 10}`.
- **`POST /api/v1/inventory/dough-batches/{batch_id}/extend`** (`OWNER`, `ADMIN`) -> `200 OK`: `{"new_expires_at": "2027-01-02", "reason": "Conservado en frío"}`.
- **`POST /api/v1/inventory/dough-batches/{batch_id}/discard`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`: `{"waste_type": "DOUGH_EXPIRED", "reason": "Lote vencido", "estimated_cost": "18.00"}`.
- **`POST /api/v1/inventory/boxes/movements`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created`: `{"size_code": "MEDIUM", "movement_type": "RESTOCK|DAMAGED|ADJUSTMENT", "quantity_delta": 50, "notes": "Envío Lima -> Chala", "estimated_cost": null}` (si `DAMAGED`, `quantity_delta` debe ser negativo e inserta automáticamente `waste_logs` con `BOX_DAMAGED`).
- **`POST /api/v1/inventory/ingredients/{ingredient_id}/molds`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created`: `{"mold_weights_grams": [1190, 1225, 1200], "notes": "3 moldes proveedor"}`.
- **`POST /api/v1/inventory/ingredients/{ingredient_id}/reconcile`** (`OWNER`, `ADMIN`) -> `200 OK`: `{"counted_stock": 3150, "notes": "Pesaje cierre"}`.
- **`GET /api/v1/inventory/waste-logs?business_date=YYYY-MM-DD`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`.
- **`POST /api/v1/inventory/waste-logs`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created` (merma informativa general/insumo sin tocar caja).
- **`GET /api/v1/lookup/document/{document_type}/{document_number}`** (todo rol activo) -> `200 OK`:
  `{"document_type": "DNI", "document_number": "12345678", "display_name": "JUAN PEREZ", "source": "CACHE|DECOLECTA|FALLBACK_MANUAL"}`.

## 5. Criterios de Aceptación Verificables (Checklist QA)
- [ ] `box_stocks` no posee columna de precio; el precio de `BOX_EXTRA` proviene exclusivamente de `product_variants.price`.
- [ ] `ingredient_size_standards` aplica `UNIQUE (ingredient_id, portion_code)` y `document_lookups` aplica `UNIQUE (document_type, document_number)`.
- [ ] Si `dough_stocks.current_stock == -10` y se registra un lote con `initial_qty = 10`, el lote nace con `remaining_qty = 0` y `status = 'DEPLETED'`, dejando `current_stock = 0`. Si `initial_qty = 12`, nace `ACTIVE` con `remaining_qty = 2` y `current_stock = 2`.
- [ ] En todo escenario de consumo y reposición se cumple `MAX(current_stock, 0) == SUM(remaining_qty WHERE status = 'ACTIVE')`.
- [ ] Ante timeout de 3.5 s en Decolecta, `/api/v1/lookup/document/...` registra el error en logs y responde `200` con `source = "FALLBACK_MANUAL"` sin bloquear al cliente.
