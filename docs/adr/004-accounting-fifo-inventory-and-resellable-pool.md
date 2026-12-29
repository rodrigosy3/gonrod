# ADR-004: Contabilidad por `payments.business_date`, Inventario FIFO/Extensible No Bloqueante y Pool Unitario `resellable_items`

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Aplicación (Modelo de Dominio e Integridad Transaccional)

## 1. Contexto
La operación real de la pizzería `gonrod` combina pedidos pagados al instante, pedidos con pago diferido o parcial (`DINE_IN`, `PICKUP`), vueltos entregados por Yape ante falta de sencillo físico, caja chica inicial, descuentos globales, pizzas Familiares Mitad y Mitad, consumo propio (`INTERNAL_CONSUMPTION`), anulaciones de pizzas ya estiradas u horneadas que pueden revenderse en el turno, lotes de masas precocidas con vida útil, stock de cajas para llevar y control de queso en gramos enteros por moldes (extensible a otros insumos en el futuro). Bloquear ventas cuando el sistema marca stock `0` detendría el mostrador en hora punta si una tanda recién producida aún no fue digitada.

## 2. Decisión
1. **Corte contable y separación estricta entre criterio de caja y criterio operativo:**
   - Toda marca temporal se evalúa en zona `America/Lima` restando `business_settings.business_day_cutoff_time` (`02:00:00` por defecto) para obtener `business_date`.
   - **Criterio de caja (flujos monetarios):** El cuadre diario, el efectivo físico esperado, el saldo Yape y los ingresos monetarios de los reportes diario y mensual agregan estrictamente por **`payments.business_date`** (filtrando `payments.status = 'ACTIVE'`) y **`expenses.business_date`**. Un pedido `PENDING` creado antes del cierre y cobrado al día siguiente impacta la caja del día en que efectivamente ingresó el dinero.
   - **Criterio operativo (volumen físico):** Las métricas de cantidad de pedidos, pizzas por variedad/tamaño, consumo propio y pedidos pendientes de cobro al cierre agrupan por **`orders.business_date`**.
2. **Invariantes matemáticos de caja diaria y caja chica:**
   - `opening_cash_amount` pertenece al `business_date`: la primera sesión abierta del día precarga `business_settings.default_opening_cash` (`S/ 50.00`); cualquier reapertura posterior en el mismo `business_date` hereda el `opening_cash_amount` de la primera sesión del día sin duplicarlo (salvo modificación manual explícita auditada).
   - Para todo pago en `CASH` (`status = 'ACTIVE'`), se valida `cash_received IS NULL OR (cash_received - amount - change_via_yape >= 0)` y rige la identidad exacta:
     - `efectivo_esperado = opening_cash_del_dia + SUM(cash.amount) + SUM(cash.change_via_yape) - SUM(expenses_cash.amount)`
     - `saldo_neto_yape = SUM(yape.amount) - SUM(cash.change_via_yape) - SUM(expenses_yape.amount)`
   - Los pedidos `INTERNAL_CONSUMPTION` (`total_amount = 0.00`), los pagos `VOIDED` y los registros en `waste_logs` quedan excluidos matemáticamente de las ventas e ingresos/egresos de caja.
3. **Catálogo, Mitad y Mitad y fuente única de precios de cajas:**
   - `product_variants.price` es la **única fuente de verdad de precios** (incluyendo ítems `BOX_EXTRA`; `box_stocks` no almacena precios).
   - Regla de descuento de caja (`deduct_box`): en pizzas `TAKEOUT` y `PICKUP` vale `true` por defecto a S/ 0 (`TAKEOUT_AUTO`, permitiéndose desmarcar); en pizzas `DINE_IN` vale `false`; en ítems `BOX_EXTRA` vale siempre `true` (`SOLD_EXTRA`).
   - **Mitad y Mitad:** Permitida exclusivamente cuando tanto `product_variant_id` como `second_product_variant_id` son pizzas de tamaño `FAMILIAR`. Cobra `MAX(v1.price, v2.price)` y descuenta exactamente **1 masa `FAMILIAR`** y **1 porción estándar de queso `FAMILIAR`** (más extras explícitos si se agregaron).
4. **Stock FIFO no bloqueante con absorción de déficit e inventario extensible de ingredientes:**
   - Al descontar masas (`SELECT ... FOR UPDATE` sobre `dough_stocks` y `dough_batches` activos ordenados por `produced_date ASC, created_at ASC`), si los lotes activos no cubren la demanda, `dough_stocks.current_stock` pasa a negativo sin bloquear la venta.
   - Al registrar un lote nuevo con `initial_qty = Q` mientras `current_stock < 0`, el lote absorbe el déficit (`remaining_qty = MAX(0, Q + current_stock)`). Si `remaining_qty == 0`, el lote se inserta directamente con `status = 'DEPLETED'`. Los lotes vencidos nunca se descuentan automáticamente: exigen decisión explícita de la dueña (descarte a merma o extensión auditada de `expires_at` conservando `original_expires_at`).
   - `ingredients` incorpora campos extensibles de inventario (`tracks_stock`, `stock_unit`, `current_stock`, `min_stock_alert`, `notify_low_stock`) apoyados en `ingredient_size_standards` (`UNIQUE (ingredient_id, portion_code)`) e `ingredient_movements`, activando en el MVP el control no bloqueante del **queso** en gramos enteros (compras por moldes con pesos individuales y reconciliación física directa).
5. **Pool unitario de pizzas revendibles sin dependencia circular (`resellable_items`):**
   - `order_items` **no** contiene clave foránea hacia `resellable_items`.
   - `resellable_items` referencia `source_order_item_id` (`NOT NULL`) y `resold_order_item_id` (`NULLABLE`, con índice único parcial `UNIQUE (resold_order_item_id) WHERE resold_order_item_id IS NOT NULL`).
   - **Granularidad unitaria estricta:** Cada fila en `resellable_items` representa **1 pizza física**. Si se anula un `order_item` con `quantity = N` enviándolo al pool revendible (`UNBAKED` o `BAKED`), se insertan `N` filas individuales `AVAILABLE`. Al revender una fila del pool, se bloquea `FOR UPDATE`, se vincula su `resold_order_item_id` al nuevo `order_item` (`quantity = 1`), cambia a `SOLD` y **no vuelve a descontar masa ni queso** (descontando caja únicamente si la nueva venta requiere `deduct_box = true` y no fue cubierta antes).

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Exactitud contable ante pagos diferidos, vueltos por Yape, descuentos y reventa de anulados sin dependencias circulares en PostgreSQL/Alembic.
  - Continuidad operativa total en mostrador (cero rechazos por desfase de digitación de stock) y extensibilidad para controlar nuevos insumos medibles desde Ajustes sin futuras migraciones DDL.
- **Qué se sacrifica:**
  - Mayor densidad de reglas en `InventoryService`, `OrderService` y `CashService`, mitigada mediante transacciones atómicas con *rollback* obligatorio y suite exhaustiva de pruebas unitarias e integración.

## 4. Consecuencias e Invariantes
- En todo instante debe cumplirse `MAX(dough_stocks.current_stock, 0) == SUM(dough_batches.remaining_qty WHERE status = 'ACTIVE')` para cada `size_code`.
- Ningún agregado financiero en SQL puede omitir la cláusula `payments.status = 'ACTIVE'` ni mezclar `orders.business_date` con `payments.business_date`.
