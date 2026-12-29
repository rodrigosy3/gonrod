# Handoff 08 — Frontend: Cuadre Diario, Inventario FIFO/Queso, Recordatorios, Reporte Mensual Imprimible y Ajustes RBAC

- **Rol asignado:** `frontend-ui` (`.agents/roles/frontend-ui.md`)
- **Dependencias previas:** `docs/handoffs/06-frontend-foundation-auth-and-shell.md`, `docs/handoffs/07-frontend-pos-orders-and-printing.md` y contratos de `docs/handoffs/01` al `04`
- **ADRs aplicables:** `docs/adr/002-tri-channel-auth-rbac-and-audit.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`, `docs/adr/005-idempotent-scheduler-and-outbound-telegram.md`, `docs/adr/006-realtime-pwa-and-css-thermal-printing.md`

## 1. Objetivo y Alcance
Completar las vistas operativas y administrativas de la PWA: tablero simple de cuadre diario y egresos (con verificación/reclasificación rápida de Yape), gestión de inventario no bloqueante (lotes FIFO de masas con extensión/descarte de vencidos, cajas, moldes y reconciliación física de queso/ingredientes, mermas), recordatorios de boleta/factura, vista dedicada de Reporte Mensual imprimible a PDF desde navegador y sección de Ajustes, PATs MCP, *kill switch*, gestión RBAC de usuarios y visor de `audit_logs`.

### Archivos dentro de alcance
- `frontend/src/api/` (`cashApi.ts`, `inventoryApi.ts`, `remindersApi.ts`, `reportsApi.ts`, `usersApi.ts`, `mcpTokensApi.ts`, `auditApi.ts` + *mocks* tipados bajo `VITE_USE_MOCKS`)
- `frontend/src/features/cash/` (`DailyCashPage.tsx`, `PendingYapeList.tsx`, `ExpenseQuickForm.tsx`)
- `frontend/src/features/inventory/` (`InventoryPage.tsx`, `DoughBatchesPanel.tsx`, `ExpiredBatchActionModal.tsx`, `BoxStockPanel.tsx`, `TrackedIngredientsPanel.tsx`, `CheeseMoldsModal.tsx`, `WasteLogPanel.tsx`)
- `frontend/src/features/reminders/` (`BillingRemindersPage.tsx`)
- `frontend/src/features/reports/` (`MonthlyReportPage.tsx`, `reportPrintA4.css`)
- `frontend/src/features/settings/` (`SettingsPage.tsx`, `BusinessScheduleForm.tsx`, `StorePauseControl.tsx`, `CatalogAndIngredientsAdmin.tsx`, `McpTokensAndKillSwitch.tsx`, `UsersRbacAdmin.tsx`, `AuditLogsViewer.tsx`)
- `tests/ui/test_cash_inventory_and_settings.test.tsx`

---

## 2. Especificación Funcional por Vista y Contratos Consumidos

### 2.1 Tablero Simple de Cuadre Diario y Egresos (`OWNER`, `ADMIN`, `CASHIER`)
- Consume `GET /api/v1/cash/daily-summary` y `GET /api/v1/cash/expenses`, actualizándose en vivo ante eventos WS `cash.updated` y `order.updated`.
- Muestra con jerarquía visual limpia (sin densidad tipo ERP):
  1. **Efectivo físico esperado en cajón:** desglosando `Caja chica base` (`opening_cash_amount`, aclarando que no suma a ventas) `+ Ventas en efectivo + Vueltos dados por Yape - Egresos en efectivo`.
  2. **Saldo neto Yape:** desglosando `Ventas Yape (Verificadas vs. Por verificar) - Vueltos dados por Yape - Egresos por Yape`.
  3. **Lista secuencial de Yapes pendientes de verificación:** cada fila muestra `#ticket`, hora, monto y botón `[Verificar Yape]` (`POST /api/v1/cash/payments/{id}/verify-yape`), además de buscador rápido por monto para reclasificar un pago registrado por error como `CASH` hacia `YAPE` verificado.
  4. **Pedidos del día con pago pendiente o parcial (`PENDING` / `PARTIAL`):** acceso directo para registrar su cobro cuando el cliente recoge o termina.
  5. **Registro ágil de egresos diarios** (`POST /api/v1/cash/expenses`: categoría, descripción breve, monto y método de pago).

### 2.2 Inventario FIFO, Cajas, Queso/Ingredientes y Mermas (`OWNER`, `ADMIN`, `CASHIER`)
- Consume `GET /api/v1/inventory/summary`, `GET /api/v1/resellables?status=AVAILABLE` y `GET /api/v1/inventory/waste-logs`, hidratado por WS `stock.updated` y `resellable.updated`.
- **Masas FIFO (`DoughBatchesPanel.tsx`):**
  - Alta rápida de nueva tanda (`size_code`, `produced_date` hoy por defecto, `initial_qty`). Si el tamaño tenía stock negativo, muestra aviso informativo indicando cuántas unidades absorberán el déficit pendiente.
  - Si un lote tiene `is_expired_pending_review === true`, destaca tarjeta accionable con dos opciones explícitas:
    - `[Descartar por merma]` -> `POST /api/v1/inventory/dough-batches/{id}/discard`.
    - `[Conservar / Extender fecha]` (`OWNER`, `ADMIN`) -> `POST /api/v1/inventory/dough-batches/{id}/extend` pidiendo nueva fecha y motivo.
- **Cajas (`BoxStockPanel.tsx`):** Entrada de envíos (`RESTOCK`), baja por caja dañada (`DAMAGED`) y ajuste.
- **Ingredientes Rastreados / Queso (`TrackedIngredientsPanel.tsx`):**
  - Muestra stock actual en gramos enteros (incluso si bajó a negativo).
  - Botón `[Ingresar moldes]` (`POST /api/v1/inventory/ingredients/{id}/molds`): permite añadir `1..N` pesos individuales en gramos (ej. `1190`, `1215`, `1200`), mostrando la suma automática antes de guardar.
  - Botón `[Reconciliar peso físico]` (`OWNER`, `ADMIN` -> `POST /api/v1/inventory/ingredients/{id}/reconcile`): ingresa el peso real pesado en balanza para cuadrar diferencias de porcionado.
- **Pool Revendible sobrante y Mermas:** Permite descartar a merma pizzas `AVAILABLE` no vendidas al cierre (`POST /api/v1/resellables/{id}/discard`) y listar `waste_logs` aclarando visualmente que son registros informativos que no descuentan dinero de caja.

### 2.3 Recordatorios de Boletas/Facturas y Reporte Mensual Imprimible
- **Recordatorios (`BillingRemindersPage.tsx` — `OWNER`, `ADMIN`, `CASHIER`):** Alta y listado de `BOLETA`/`FACTURA` pendientes con autocompletado DNI/RUC (`GET /api/v1/lookup/document/...`) y botón `[Marcar emitido]` (`PATCH /api/v1/billing-reminders/{id}`).
- **Reporte Mensual (`MonthlyReportPage.tsx` — exclusivo `OWNER`, `ADMIN`):**
  - Selector de `año` y `mes` contra `GET /api/v1/reports/monthly?year=YYYY&month=MM`.
  - Presenta resumen financiero (criterio de caja por `payments.business_date`), resumen operativo de pizzas/variedades/consumo propio (por `orders.business_date`), métricas de horario real (excluyendo `AUTO_TIMEOUT` y pausas), resumen informativo de mermas y desglose diario.
  - Incluye botón `[Imprimir / Guardar PDF]` gobernado por `reportPrintA4.css` (`@media print` formato A4 limpio sin menús laterales ni controles interactivos).

### 2.4 Ajustes, Modo Pausa, PATs MCP, Usuarios RBAC y Auditoría (`OWNER`, `ADMIN`)
- **Configuración operativa y Modo Pausa:** Edición de `business_settings` y `report_schedules` (horarios referenciales, ventana de gracia, días no laborables con selector de días de la semana, hora de corte contable, caja chica base, vida útil de masas, activación y horarios de reportes Telegram) y control de `"Cerrado temporalmente (Modo Pausa)"` sin exigir fecha de fin (`POST /api/v1/store/pauses/start` y `/resume`).
- **Catálogo e Ingredientes Extensibles:** Edición de precios en `product_variants` (única fuente de verdad, incluyendo `BOX_EXTRA`), gestión de ingredientes (`is_custom_option`, `is_extra_option`, `tracks_stock`, `min_stock_alert`, `notify_low_stock`) y edición de `ingredient_size_standards` (`PERSONAL`, `MEDIUM`, `FAMILIAR`, `EXTRA_PORTION`).
- **Seguridad MCP:** Interruptor global `mcp_enabled` (*Kill Switch*, habilitado solo para `OWNER`; deshabilitado en modo lectura para `ADMIN`) y creación/revocación de PATs (`POST/DELETE /api/v1/mcp-tokens`), mostrando el `plain_token` (`gonrod_pat_...`) en un diálogo de única visualización con advertencia de que no volverá a mostrarse.
- **Usuarios RBAC y `AuditLogsViewer.tsx`:**
  - Si el usuario actual es `ADMIN`, el formulario de usuarios solo ofrece roles `CASHIER` y `WAITER`, oculta botones de edición sobre filas `OWNER`/`ADMIN` y oculta por completo acciones de eliminación (`DELETE`).
  - Si es `OWNER`, permite gestión completa (deshabilitando visualmente el botón eliminar sobre sí mismo cuando solo existe 1 `OWNER` activo, respaldado por el candado `409` del backend).
  - Visor paginado de solo lectura sobre `GET /api/v1/audit-logs`.

## 3. Criterios de Aceptación Verificables (Checklist QA)
- [ ] Verificar o reclasificar un pago Yape actualiza instantáneamente los saldos de efectivo esperado y Yape sin recargar la página.
- [ ] Un usuario `ADMIN` no ve controles de eliminación de usuarios ni puede seleccionar roles `OWNER` o `ADMIN` al crear/editar cuentas, ni puede conmutar el *kill switch* `mcp_enabled`.
- [ ] Al crear un PAT MCP, el valor `gonrod_pat_...` se muestra una sola vez y desaparece al cerrar el diálogo, listándose luego únicamente por `token_prefix` y `last_used_at`.
- [ ] La vista de Reporte Mensual imprime limpiamente en formato A4 desde el navegador sin cortar tablas y es inaccesible (`403` / ruta protegida) para `CASHIER` y `WAITER`.
