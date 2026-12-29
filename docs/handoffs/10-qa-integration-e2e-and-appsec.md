# Handoff 10 — QA / Auditoría: Integración API/BD, Flujo Crítico E2E y Compuerta AppSec

- **Rol asignado:** `qa-auditor` (`.agents/roles/qa-auditor.md`)
- **Dependencias previas:** Implementación completada de `docs/handoffs/01` al `09`
- **ADRs aplicables:** `docs/adr/001` al `docs/adr/006`

## 1. Objetivo y Alcance
Ejecutar una auditoría adversarial independiente sobre el monolito modular, la PWA y los manifiestos de infraestructura contrastando línea por línea el código real frente a los contratos congelados en `docs/handoffs/01` al `09`, automatizar las pruebas de integración sobre PostgreSQL real (`tests/integration/`) y la prueba E2E del flujo crítico de negocio (`tests/e2e/`), y emitir el veredicto formal de calidad (`APROBADO` o `BLOQUEADO`).

### Archivos dentro de alcance (estrictamente dentro de `write` de `qa-auditor.md`)
- `tests/integration/conftest.py`
- `tests/integration/test_rbac_audit_and_ws_security.py`
- `tests/integration/test_fifo_cheese_and_resellables.py`
- `tests/integration/test_cash_deferred_payments_and_reports.py`
- `tests/integration/test_scheduler_and_mcp_guardrails.py`
- `tests/e2e/test_critical_pos_to_cash_flow.spec.ts` (o suite E2E equivalente según herramienta instalada en el repositorio)
- `docs/STATE.md` (registro del veredicto final)
- `docs/handoffs/qa-*.md` *(prohibido crearlo automáticamente; persistir únicamente si existen hallazgos relevantes y el usuario lo autoriza explícitamente según `qa-auditor.md` Sec. 3 y 6)*

> **Prohibición dura (`qa-auditor.md` Sec. 3):** Estrictamente prohibido editar, parchar o corregir archivos en `backend/`, `frontend/`, `migrations/` o `deploy/`. Todo defecto detectado debe reportarse con archivo, línea exacta, pasos de reproducción, resultado esperado vs. real y rol responsable (`backend`, `frontend-ui` o `devops`).

---

## 2. Fase A — Auditoría Funcional, Suite de Integración y Flujo E2E (Por Defecto)

### 2.1 Matriz Obligatoria de Pruebas de Integración (`tests/integration/` contra PostgreSQL real + Alembic)
1. **Unicidades e Integridad DDL:**
   - Verificar que la BD proviene exclusivamente de `alembic upgrade head` (cero `create_all` en código de producción).
   - Comprobar en PostgreSQL las restricciones: `uq_users_username_active` (`WHERE deleted_at IS NULL`), `uq_ingredient_size_standards_ing_portion` (`UNIQUE (ingredient_id, portion_code)`), `uq_document_lookups_type_number` (`UNIQUE (document_type, document_number)`), ausencia de columna de precio en `box_stocks`, ausencia de FK desde `order_items` hacia `resellable_items`, e índice único parcial `uq_resellable_items_resold_order_item` (`WHERE resold_order_item_id IS NOT NULL`).
2. **RBAC Estricto, Candado del Último `OWNER` e Inmutabilidad de `audit_logs`:**
   - `CUSTOMER` bloqueado (`403`) en login y endpoints.
   - `ADMIN` bloqueado (`403`) al intentar crear/editar cuentas `OWNER`/`ADMIN`, al invocar cualquier `DELETE` de usuarios o al alterar `mcp_enabled`.
   - Intento concurrente o secuencial de eliminar al único `OWNER` activo rechazado con `409 CONFLICT`; con 2 `OWNER` activos, eliminar uno aplica *soft delete* (`deleted_at IS NOT NULL`), revoca sus tokens y permite reutilizar su `username` en un alta futura sin romper FKs históricas.
   - Verificar ausencia de rutas o métodos de edición/borrado sobre `audit_logs` y creación de trazas con `source_channel` (`PWA`, `MCP`, `SYSTEM`).
3. **FIFO No Bloqueante, Queso en Gramos y Pool Unitario `resellable_items`:**
   - Venta sin stock lleva `dough_stocks.current_stock` a negativo (ej. `-5`) sin error HTTP; ingreso posterior de lote `initial_qty = 5` inserta el lote directamente con `remaining_qty = 0` y `status = 'DEPLETED'` dejando `current_stock = 0`.
   - Pizza Familiar Mitad y Mitad cobra `MAX(p1, p2)` y descuenta exactamente 1 masa `FAMILIAR` y 1 porción estándar de queso `FAMILIAR` (rechazando Mitad y Mitad en `PERSONAL` o `MEDIUM` con `422`).
   - Anular un `order_item` con `quantity = 2` hacia `RESELLABLE_POOL` crea **2 filas unitarias independientes** en `resellable_items`; revender 1 fila en un nuevo pedido la enlaza vía `resold_order_item_id`, cambia su estado a `SOLD` y **no vuelve a descontar masa ni queso**.
4. **Criterio de Caja por `payments.business_date` vs. Volumen por `orders.business_date`:**
   - Pedido `PICKUP` creado en `business_date = D` como `PENDING` de pago y cobrado en `D + 1`: verificar que `GET /api/v1/cash/daily-summary?business_date=D` **no** incluye ese dinero (pero sí lista el pedido como pendiente de cobro del día `D`), mientras que el cuadre de `D + 1` **sí** suma el ingreso monetario, y el conteo operativo de pizzas producidas permanece en `D`.
   - Verificar identidad `expected_physical_cash = opening_cash_amount + cash_sales + yape_change_out - cash_expenses`, herencia sin duplicación de `opening_cash_amount` al abrir una segunda sesión el mismo `business_date`, y exclusión absoluta de pagos `VOIDED`, pedidos `INTERNAL_CONSUMPTION` y registros de `waste_logs` en los montos de caja.
5. **Idempotencia de *Scheduler* (6 Tipos) y Guardias de `gonrod-mcp`:**
   - Ejecutar múltiples ticks del *scheduler* y comprobar 0 duplicados en `report_deliveries` para los 6 `delivery_type`, silenciamiento durante `store_pauses` y fuera de `[reference_open_time, reference_close_time]`, y transición a `AUTO_TIMEOUT` (excluida de métricas reales del Reporte Mensual).
   - En `gonrod-mcp`: comprobar rechazo `COOLDOWN_ACTIVE` antes de cumplirse `cooldown_until`, consumo atómico único `used_at` ante llamadas concurrentes a `confirm_action`, ejecución directa de `READY`/`DELIVERED` solo cuando hay 1 coincidencia exacta única (exigiendo confirmación ante `>= 2` pedidos similares), e invocación efectiva de `LookupService` al agendar un recordatorio o pedido con `DNI`/`RUC` desde MCP.

### 2.2 Prueba E2E Exclusiva del Flujo Crítico (`tests/e2e/`)
Validar de extremo a extremo sobre navegador real:
1. Inicio de sesión como `OWNER` o `CASHIER` -> verificación de conexión `/ws` por ticket efímero (confirmando ausencia de JWT en la URL de red y ausencia de tokens en `localStorage`).
2. Apertura de sesión de tienda con caja chica `S/ 50.00`.
3. Creación rápida (`<= 3` interacciones) de un pedido `TAKEOUT` con descuento FIFO de masa, gramos de queso y 1 caja `TAKEOUT_AUTO`, cobrado en `CASH` con `cash_received = 50.00` y `change_via_yape` aplicable -> verificación del estado `"Sin imprimir"` y generación DOM de los 2 tickets CSS 58 mm (`PAGADO`) + marcado como impreso.
4. Verificación en la vista de Cuadre Diario de que el efectivo esperado, el saldo Yape y el stock restante coinciden al centavo y al gramo en tiempo real.

---

## 3. Fase B — Compuerta de Auditoría Profunda AppSec (Bajo Autorización)

Al finalizar la Fase A y entregar el reporte funcional en el chat, preguntar explícitamente al usuario si autoriza ejecutar la **Fase B (Auditoría AppSec)**:
- Pruebas de reuso de `refresh_token` rotado (detección de robo de sesión) y atributos de cookie (`HttpOnly`, `SameSite`, `Secure`).
- Intento de conexión `/ws` reutilizando un ticket ya consumido, ticket vencido (`> 30 s`) o inyectando `?token=<jwt>`.
- Pruebas IDOR y escalamiento de privilegios entre `WAITER`, `CASHIER`, `ADMIN` y `OWNER` tanto en REST como usando PATs de cada rol en `/mcp`.
- Validación de entradas maliciosas (SQLi en filtros/búsquedas `#ticket`/nombres, XSS almacenado en `customer_name`, `customer_note`, `discount_reason` y formato HTML de Telegram) e inspección de logs para descartar fuga de tokens o secretos.

## 4. Criterios de Cierre de Auditoría
- Emitir veredicto claro (`APROBADO` únicamente con **0 hallazgos Críticos o Altos**; `BLOQUEADO` si existe al menos 1 hallazgo Crítico o Alto).
- Actualizar `docs/STATE.md` con el veredicto y los bloqueos pendientes por rol (si los hubiera).
