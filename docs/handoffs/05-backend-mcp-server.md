# Handoff 05 — Backend: Servidor `gonrod-mcp` (FastMCP, Auth PAT, Confirmación Anti-Alucinación y Herramientas)

- **Rol asignado:** `backend` (`.agents/roles/backend.md`)
- **Dependencias previas:** `docs/handoffs/01-backend-core-auth-and-store.md`, `docs/handoffs/02-backend-catalog-inventory-and-lookup.md`, `docs/handoffs/03-backend-orders-cash-and-reminders.md`, `docs/handoffs/04-backend-reporting-scheduler-and-telegram.md`
- **ADRs aplicables:** `docs/adr/001-modular-monolith-single-worker.md`, `docs/adr/002-tri-channel-auth-rbac-and-audit.md`, `docs/adr/003-mcp-risk-based-confirmation.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`

## 1. Objetivo y Alcance
Implementar el adaptador `gonrod-mcp` dentro del monolito modular (`backend/app/mcp_server/`) montado en `/mcp`, con autenticación obligatoria por PAT (`gonrod_pat_...`), respeto inmediato al *kill switch* global `business_settings.mcp_enabled`, propagación de RBAC y auditoría (`source_channel = 'MCP'`), guardia transaccional anti-alucinación (`ctx.elicit()` nativo con *fallback* `prepare_* -> confirm_action` con *cooldown* y consumo atómico `used_at`), excepción de coincidencia exacta única para transiciones `READY`/`DELIVERED` e integración directa con `LookupService` (Decolecta) y los servicios de dominio.

### Archivos dentro de alcance
- `backend/app/mcp_server/server.py` (instancia `FastMCP("gonrod-mcp")`, middleware ASGI de autenticación Bearer PAT + *kill switch* + contexto de usuario)
- `backend/app/mcp_server/confirmation.py` (orquestador de `elicitation` y borradores `mcp_pending_actions`)
- `backend/app/mcp_server/tools_read.py` (herramientas de consulta y búsqueda)
- `backend/app/mcp_server/tools_write.py` (herramientas de mutación y `confirm_action`)
- Montaje de `/mcp` en `backend/app/main.py`
- `tests/unit/test_mcp_auth_and_confirmation.py`, `tests/unit/test_mcp_ready_delivered_matching.py`

---

## 2. Seguridad, Autenticación PAT y *Kill Switch* en `/mcp`

1. **Verificación de *Kill Switch* Global:** En cada solicitud entrante a `/mcp`, consultar `business_settings.mcp_enabled`. Si es `FALSE`, rechazar inmediatamente con HTTP `503 Service Unavailable` (`{"error": {"code": "MCP_DISABLED", "message": "El canal MCP está deshabilitado en Ajustes"}}`).
2. **Autenticación Bearer PAT:**
   - Extraer `Authorization: Bearer gonrod_pat_<secret>`. Si falta o no inicia con `gonrod_pat_`, responder `401 Unauthorized`.
   - Calcular `SHA-256` hex del token completo y buscar en `mcp_api_tokens` unido con `users`:
     - Debe cumplirse: `token.revoked_at IS NULL`, `(token.expires_at IS NULL OR token.expires_at > NOW())`, `user.is_active == TRUE`, `user.deleted_at IS NULL` y `user.role != 'CUSTOMER'`.
   - Actualizar `token.last_used_at = NOW()` e inyectar el contexto autenticado (`user_id`, `username`, `role`, `mcp_token_id`) para todas las invocaciones de herramientas de esa petición.
3. **Aplicación de Matriz RBAC:** Cada herramienta MCP valida el `role` del titular del PAT con exactamente las mismas reglas de negocio que los endpoints REST (ej. un PAT de un `WAITER` no puede registrar egresos, reclasificar pagos Yape ni consultar `get_monthly_report`).

---

## 3. Protocolo de Confirmación Anti-Alucinación (`confirmation.py`)

### 3.1 Mutaciones Financieras, de Inventario y Anulaciones
Para toda escritura sobre pedidos, pagos, conciliaciones Yape, descuentos, egresos, lotes de masa, cajas, moldes/reconciliación de queso, mermas o recordatorios de comprobantes:
1. **Validación previa en seco (*Dry-Run*):** Antes de solicitar confirmación, resolver nombres/variantes, consultar `LookupService` si se proporcionó `DNI`/`RUC` sin nombre, calcular precios exactos, impuestos/descuentos o deltas de stock y construir un `preview_summary` claro en español.
2. **Rama A — Cliente con soporte `elicitation`:**
   - Invocar `ctx.elicit(message=preview_summary, response_type=ConfirmationSchema)`.
   - Solo si el usuario confirma explícitamente (`accepted == True`), abrir transacción y ejecutar el método de `modules/*/service.py` con `source_channel = 'MCP'`.
3. **Rama B — *Fallback* determinista en dos fases (`mcp_pending_actions`):**
   - Si el cliente MCP no soporta `elicitation`, la herramienta de escritura persiste una fila en `mcp_pending_actions` con:
     - `cooldown_until = NOW() + INTERVAL '1 second' * settings.mcp_confirm_cooldown_seconds` (por defecto `4` segundos).
     - `expires_at = NOW() + INTERVAL '5 minutes'`.
     - `used_at = NULL`.
   - Devuelve al LLM: `{"status": "CONFIRMATION_REQUIRED", "pending_action_id": "uuid", "summary": preview_summary, "instruction": "Muestra este resumen exacto al usuario y detén tu turno. Solo invoca confirm_action después de que el usuario responda afirmativamente."}`.
4. **Herramienta `confirm_action(pending_action_id: str)`:**
   - Verifica primero si el borrador existe para `user_id`:
     - Si `NOW() < cooldown_until`: rechaza sin consumir (`"error": "COOLDOWN_ACTIVE: Debes esperar la respuesta explícita del usuario en un nuevo turno antes de confirmar."`).
     - Si `used_at IS NOT NULL`: rechaza (`"error": "ACTION_ALREADY_USED"`).
     - Si `NOW() >= expires_at`: rechaza (`"error": "ACTION_EXPIRED"`).
   - Reclama de forma atómica en una sola instrucción SQL:
     `UPDATE mcp_pending_actions SET used_at = NOW() WHERE id = :id AND user_id = :uid AND used_at IS NULL AND expires_at > NOW() AND cooldown_until <= NOW() RETURNING *`.
   - Si la actualización retorna la fila, ejecuta la operación del servicio de dominio dentro de la misma transacción (si el servicio lanza excepción de negocio, el *rollback* revierte o marca el fallo de forma consistente; ningún reintento concurrente puede ejecutarla dos veces).

### 3.2 Regla Especial para `update_order_operational_status` (`READY` / `DELIVERED`)
- Recibe filtros descriptivos del turno actual (`order_number?: int`, `customer_name?: str`, `order_type?: str`, `mentioned_items?: list[str]`, `target_status: "READY" | "DELIVERED"`).
- Consulta los pedidos activos (`operational_status IN ('PREPARING', 'READY')`) del `business_date` actual:
  - **Coincidencia exacta única:** Si **exactamente 1 pedido** coincide con todos los datos e ítems mencionados sin contradicción ni omisión ambigua, actualiza `operational_status = target_status` directamente sin pedir confirmación, registra en `audit_logs` (`source_channel = 'MCP'`) y emite WS `order.updated`.
  - **Ambigüedad (`>= 2` candidatos) o discrepancia parcial:** No muta la base de datos; si hay múltiples candidatos o coincidencia parcial, devuelve la lista numerada con `#order_number` y detalle o abre borrador de confirmación en `mcp_pending_actions` exigiendo confirmación explícita. Si hay `0` coincidencias, informa que no se encontró ningún pedido activo con esos datos.

---

## 4. Catálogo Exacto de Herramientas `gonrod-mcp`

### 4.1 Herramientas de Lectura (`tools_read.py` — Ejecución Directa)
1. `get_store_and_daily_cash_summary(business_date: str | None = None)` — Estado de tienda/pausa y cuadre diario por `payments.business_date` (`OWNER`, `ADMIN`, `CASHIER`).
2. `get_inventory_status()` — Stock de masas + lotes FIFO (con alertas de vencimiento), cajas, ingredientes rastreados (queso en gramos) y pizzas `AVAILABLE` en `resellable_items` (todos los roles activos).
3. `list_active_orders(business_date: str | None = None, order_number: int | None = None, payment_status: str | None = None)` — Pedidos del turno, pendientes de pago o búsqueda por `#ticket` (todos los roles activos).
4. `find_payments_for_yape_reconciliation(amount: str, business_date: str | None = None)` — Busca en el `business_date` pagos `ACTIVE` con `amount` exacto que estén en `(payment_method = 'YAPE' AND verification_status = 'PENDING')` o `(payment_method = 'CASH' AND change_via_yape = 0)`, devolviendo `#order_number`, hora, ítems y estado actual (`OWNER`, `ADMIN`, `CASHIER`).
5. `list_pending_invoice_reminders()` — Recordatorios de boletas y facturas en `PENDING` (`OWNER`, `ADMIN`, `CASHIER`).
6. `lookup_customer_document(document_type: str, document_number: str)` — Consulta `DNI`/`RUC` a través de `LookupService` (caché PostgreSQL + proxy Decolecta con *fallback* limpio) (todos los roles activos).
7. `get_monthly_report(year: int, month: int)` — Reporte mensual SQL determinista completo (`OWNER`, `ADMIN`).

### 4.2 Herramientas de Escritura y Despacho (`tools_write.py`)
1. `update_order_operational_status(...)` — Transición `READY`/`DELIVERED` sujeta a la regla de coincidencia exacta única de la Sección 3.2 (todos los roles activos).
2. `create_order(...)` — Crea pedido (`DINE_IN`, `TAKEOUT`, `PICKUP`, `INTERNAL_CONSUMPTION`, Mitad y Mitad Familiar, `Personalizada`, pool `resellable_item_id`, descuento global, pagos/vuelto Yape), resolviendo `customer_dni` vía `LookupService` en la fase de previsualización (confirmación obligatoria; respeta permisos RBAC).
3. `cancel_order(...)` — Anula pedido especificando destino unitario de cada pizza (`RETURN_STOCK | RESELLABLE_POOL | WASTE`) (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
4. `reconcile_yape_payment(payment_id: str)` — Verifica un Yape `PENDING` o reclasifica un pago `CASH` (`change_via_yape == 0`) a `YAPE` `VERIFIED` (confirmación concisa obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
5. `register_expense(category: str, description: str, amount: str, payment_method: str)` — Registra gasto diario variable (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
6. `register_dough_batch(size_code: str, initial_qty: int, produced_date: str | None = None)` — Ingresa tanda FIFO de masas con absorción de déficit (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
7. `register_cheese_molds(mold_weights_grams: list[int], notes: str | None = None)` y `reconcile_ingredient_weight(ingredient_name: str, counted_stock: int, notes: str | None = None)` — Ingreso de moldes por pesos individuales o reconciliación física en gramos enteros (confirmación obligatoria; moldes `OWNER|ADMIN|CASHIER`, reconciliación `OWNER|ADMIN`).
8. `register_box_movement(size_code: str, movement_type: str, quantity_delta: int, notes: str | None = None)` — Entrada o baja por daño de cajas (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
9. `register_waste_log(waste_type: str, quantity: str, reason: str, estimated_cost: str | None = None)` — Registro informativo de merma (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
10. `schedule_invoice_reminder(document_type: str, customer_document_number: str, amount: str, customer_name: str | None = None, order_number: int | None = None, notes: str | None = None)` — Agenda recordatorio de `BOLETA`/`FACTURA`, invocando automáticamente `LookupService.resolve_document` durante la preparación si `customer_name` no fue dictado para mostrar la razón social/nombre encontrado en el resumen de confirmación (confirmación obligatoria; `OWNER`, `ADMIN`, `CASHIER`).
11. `confirm_action(pending_action_id: str)` y `cancel_pending_action(pending_action_id: str)` — Confirma (tras *cooldown*) o descarta un borrador de `mcp_pending_actions`.

## 5. Criterios de Aceptación Verificables (Checklist QA)
- [ ] Desactivar `mcp_enabled` en Ajustes bloquea de inmediato cualquier llamada a `/mcp` con `503`, y revocar un PAT la bloquea con `401`.
- [ ] En el flujo de respaldo de dos fases, llamar `confirm_action` a los `100 ms` de crear el borrador falla con `COOLDOWN_ACTIVE` sin marcar `used_at`; llamarla tras cumplirse `cooldown_until` ejecuta una única vez, y un segundo intento concurrente o secuencial falla con `ACTION_ALREADY_USED`.
- [ ] `schedule_invoice_reminder` con un RUC válido sin `customer_name` resuelve la razón social mediante `LookupService` y la presenta en el resumen previo a confirmar.
- [ ] `update_order_operational_status` actualiza directo a `READY` cuando hay un único pedido activo que coincide exactamente, pero exige confirmación/aclaración cuando existen 2 pedidos activos con la misma variedad y no se especificó `#ticket`.
- [ ] Toda escritura confirmada vía MCP genera su registro en `audit_logs` con `source_channel = 'MCP'` y emite el evento WebSocket correspondiente hacia la PWA.
