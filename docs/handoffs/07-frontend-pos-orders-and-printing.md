# Handoff 07 — Frontend: POS Rápido (< 3 Interacciones), Mitad y Mitad, Pool Revendible, IndexedDB e Impresión CSS 58 mm

- **Rol asignado:** `frontend-ui` (`.agents/roles/frontend-ui.md`)
- **Dependencias previas:** `docs/handoffs/06-frontend-foundation-auth-and-shell.md` y contratos de `docs/handoffs/02-backend-catalog-inventory-and-lookup.md` y `docs/handoffs/03-backend-orders-cash-and-reminders.md`
- **ADRs aplicables:** `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`, `docs/adr/006-realtime-pwa-and-css-thermal-printing.md`

## 1. Objetivo y Alcance
Implementar el flujo operativo central de la pizzería en la PWA: pantalla POS de toma rápida de pedidos en menos de 3 interacciones para ítems estándar, soporte para `DINE_IN`, `TAKEOUT`, `PICKUP` e `INTERNAL_CONSUMPTION`, constructor de pizza `Personalizada` (máximo 4 de 15 ingredientes) y **Mitad y Mitad** (`FAMILIAR`), autocompletado DNI/RUC vía proxy Decolecta, pagos inmediatos/diferidos/parciales/mixtos con cálculo de vuelto por Yape, cola ligera en IndexedDB para borradores ante microcortes, tablero activo con buscador por `#ticket`, gestión unitaria del pool `resellable_items` y emisión de los 2 tickets térmicos de 58 mm exclusivamente con CSS `@media print`.

### Archivos dentro de alcance
- `frontend/src/api/` (`catalogApi.ts`, `ordersApi.ts`, `resellablesApi.ts`, `lookupApi.ts` + *mocks* tipados bajo `VITE_USE_MOCKS`)
- `frontend/src/offline/` (`indexedDbStore.ts`, `useCatalogCache.ts`, `useOrderDraftQueue.ts`)
- `frontend/src/printing/` (`print58mm.css`, `KitchenTicket58mm.tsx`, `CustomerTicket58mm.tsx`, `useThermalPrint.ts`)
- `frontend/src/features/pos/` (`PosPage.tsx`, `ProductGrid.tsx`, `CustomPizzaModal.tsx`, `HalfAndHalfModal.tsx`, `ResellablePoolDrawer.tsx`, `CheckoutPanel.tsx`, `ActiveOrdersBoard.tsx`, `OrderCancelDispositionModal.tsx`)
- `tests/ui/test_pos_flow_and_tickets.test.tsx`

---

## 2. Reglas de UX, Negocio y Contratos Consumidos

### 2.1 Toma Rápida (< 3 Interacciones) y Modalidades
1. **Ruta rápida estándar:** Con modalidad por defecto preseleccionada (`DINE_IN` o `TAKEOUT`), el usuario pulsa en la tarjeta de variedad directamente el botón de tamaño (`[P]`, `[M]`, `[F]`) (**1 interacción**) y pulsa `[Cobrar Efectivo]` o `[Cobrar Yape]` (o `[Enviar a Cocina - Pago Pendiente]`) (**2ª interacción**). Prohibido exigir modales intermedios cuando no se piden modificadores.
2. **Advertencia no bloqueante de tienda cerrada / Modo Pausa:** Si `store.is_open == false` o `store.is_paused == true`, mostrar una cinta discreta superior con botón opcional `"Abrir tienda / Reanudar"` sin deshabilitar los botones de registro de pedido.
3. **`Personalizada` y Mitad y Mitad:**
   - En `Personalizada`, mostrar únicamente ingredientes con `is_custom_option === true` (las 15 opciones) bloqueando al alcanzar `4` seleccionados, recordando que ya incluye base de salsa de tomate y queso.
   - El selector **Mitad y Mitad** solo se habilita para tamaño `FAMILIAR`, permitiendo elegir 2 variedades familiares y calculando en pantalla `MAX(precio_mitad_1, precio_mitad_2)`.
4. **Cajas, Pan al Ajo, Descuento Global y Cliente (`LookupService`):**
   - Al elegir `TAKEOUT` o `PICKUP`, marcar por defecto `"Incluir caja (S/ 0.00)"` con opción de desmarcar (`deduct_box_override = false`). En `DINE_IN`, permitir agregar el producto `Caja Adicional` del catálogo (`BOX_EXTRA`).
   - Interruptor simple `"Pan al ajo de cortesía"` (`includes_garlic_bread`).
   - Campo opcional `DNI / RUC`: al completar 8 u 11 dígitos, consultar `GET /api/v1/lookup/document/{DNI|RUC}/{numero}`. Si devuelve `display_name != null`, rellenar `customer_name`; si devuelve `FALLBACK_MANUAL` o demora, permitir escritura manual libre sin bloquear el botón de guardar.
   - Restricciones visuales para `WAITER`: ocultar opción `INTERNAL_CONSUMPTION`, campos de `discount_amount` y sección de registro de cobros (sus pedidos se envían siempre con `initial_payments: []`, quedando en `PENDING` de pago para caja).
5. **Cobro y Vuelto por Yape (`OWNER`, `ADMIN`, `CASHIER`):**
   - Soportar pago único (`CASH`, `YAPE`, `BANK_TRANSFER`, `CARD`), pago mixto/parcial o dejar `PENDING` ("Paga al recoger / al final").
   - Cuando el método es `CASH` y se ingresa `cash_received > amount`, mostrar `Vuelto total: S/ X.XX` y campo rápido opcional `De los cuales por Yape (change_via_yape)` validando en cliente `cash_received - amount - change_via_yape >= 0` y mostrando `Vuelto físico a entregar: S/ Y.YY`.

### 2.2 Contingencia en IndexedDB (`frontend/src/offline/`)
- Guardar en IndexedDB la última respuesta exitosa de `GET /api/v1/catalog` para renderizar la grilla de inmediato.
- Cada borrador de pedido en armado genera un `client_operation_id` (`crypto.randomUUID()`) persistido en IndexedDB. Si `POST /api/v1/orders` falla por corte de red (`TypeError` / sin conexión), conservar el borrador localmente con botón explícito `"Reintentar envío"` usando el mismo `client_operation_id` (garantizando cero duplicados si el servidor ya lo había procesado).

### 2.3 Tablero `#ticket`, Pool Unitario `resellable_items` y Anulaciones
- **Buscador rápido por `#ticket`:** Campo numérico directo (`#01`, `#14`) y filtros rápidos (`En cocina`, `Listos`, `Pendientes de pago`, `Sin imprimir`) en `ActiveOrdersBoard.tsx`, actualizado en vivo por eventos WebSocket `order.created`, `order.updated` y `resellable.updated`.
- **Reventa desde pool:** Si existen ítems en `GET /api/v1/resellables?status=AVAILABLE`, mostrar botón con contador en POS (`Pool disponible: N`) que permite añadir 1 pizza física (`resellable_item_id`, `quantity = 1` bloqueado) indicando si está `UNBAKED` o `BAKED`.
- **Anulación unitaria (`OrderCancelDispositionModal.tsx`):** Al anular un pedido (`POST /api/v1/orders/{id}/cancel`), desglosar cada pizza física individualmente (si un renglón tenía `quantity = 2`, renderizar 2 filas de decisión independientes) obligando a elegir por cada una: `Devolver a stock`, `Pasar a pool revendible (Sin hornear / Horneada)` o `Registrar como merma`.

### 2.4 Impresión Térmica 58 mm Exclusiva por CSS `@media print`
- **Prohibiciones de alcance:** Prohibido usar `navigator.usb` (WebUSB) y prohibido generar o escanear códigos QR.
- **`print58mm.css`:** `@page { size: 58mm auto; margin: 0; }`, ancho útil `48mm–54mm`, fuente de alto contraste negro puro `#000` sobre `#fff`, ocultando el resto del DOM en `@media print`.
- **Formatos obligatorios:**
  1. `KitchenTicket58mm.tsx`: **Sin precios**. Muestra `#order_number` grande, hora, modalidad clara (`MESA`, `PARA LLEVAR`, `POR RECOGER`, `CONSUMO PROPIO`), `customer_name` (si existe), ítems con tamaño, detalle de Mitad y Mitad / ingredientes de `Personalizada` / extras, línea destacada `INCLUYE PAN AL AJO` (si `true`) y `customer_note`.
  2. `CustomerTicket58mm.tsx`: Leyenda `"NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA"`, `#order_number`, fecha/hora, modalidad, cliente opcional, líneas valorizadas, línea explícita `Descuento global: -S/ X.XX` (si `discount_amount > 0` junto a `discount_reason` opcional), `TOTAL: S/ XX.XX` y recuadro tipográfico de alto contraste **`PAGADO`** (si `payment_status === 'PAID'`) o **`PENDIENTE DE PAGO`** (mostrando `Abonado: S/ A.AA` y `Saldo por pagar: S/ B.BB` si es `PENDING` o `PARTIAL`).
- **Indicador `"Sin imprimir"`:** Todo pedido con `is_printed === false` muestra un *badge* sutil `"Sin imprimir"` y acciones rápidas `[Imprimir Comanda]`, `[Imprimir Nota Cliente]` y `[Marcar impreso]` (`PATCH /api/v1/orders/{id}/mark-printed`), conservando siempre la opción de reimprimir pedidos ya impresos.

## 3. Criterios de Aceptación Verificables (Checklist QA)
- [ ] Un pedido estándar (`Americana Mediana` cobrada en efectivo exacto o Yape) se completa y persiste en `<= 2` clics/toques.
- [ ] Mitad y Mitad no puede activarse en `Personal` ni `Mediana`, y en `Familiar` muestra el precio de la variedad mayor.
- [ ] Reintentar un borrador IndexedDB con el mismo `client_operation_id` no duplica el pedido.
- [ ] La vista previa de `@media print` renderiza correctamente tanto la Comanda de Cocina (cero precios) como la Nota de Cliente (con descuento global y sello `PAGADO` / `PENDIENTE DE PAGO`) ajustadas a `58mm` sin recortes horizontales.
