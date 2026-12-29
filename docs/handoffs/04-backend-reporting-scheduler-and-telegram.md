# Handoff 04 — Backend: Reportes SQL Deterministas (Diario/Mensual), *Scheduler* Idempotente y Telegram Saliente

- **Rol asignado:** `backend` (`.agents/roles/backend.md`)
- **Dependencias previas:** `docs/handoffs/01-backend-core-auth-and-store.md`, `docs/handoffs/02-backend-catalog-inventory-and-lookup.md`, `docs/handoffs/03-backend-orders-cash-and-reminders.md`
- **ADRs aplicables:** `docs/adr/001-modular-monolith-single-worker.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`, `docs/adr/005-idempotent-scheduler-and-outbound-telegram.md`

## 1. Objetivo y Alcance
Implementar la migración `0004_report_deliveries`, el motor de agregaciones SQL deterministas para el Reporte Diario y el Reporte Mensual (respetando la separación entre `payments.business_date` para dinero y `orders.business_date` para volumen operativo), el cliente HTTP unidireccional saliente hacia Telegram Bot API y el *scheduler* asíncrono en memoria (ciclo de 60 s bajo `--workers 1`) con idempotencia fuerte para los 6 tipos de entrega/alerta, disparo híbrido de cierre, autocierre `AUTO_TIMEOUT`, respeto a días no laborables y Modo Pausa, y purga de `mcp_pending_actions` vencidos.

### Archivos dentro de alcance
- `.env.example` (sección `TELEGRAM` con `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_TIMEOUT_SECONDS=10`)
- `migrations/versions/0004_report_deliveries.py`
- `backend/app/modules/reporting/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `telegram_client.py`, `formatter.py`, `scheduler.py`, `router.py`)
- Integración de `scheduler.py` en `lifespan` de `backend/app/main.py`
- `tests/unit/test_scheduler_idempotency.py`, `tests/unit/test_monthly_and_daily_reports.py`

---

## 2. Contrato de Base de Datos (Migración `0004_report_deliveries`)

### 2.1 Tabla `report_deliveries`
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `delivery_type` | `VARCHAR(30)` | `NOT NULL CHECK (delivery_type IN ('DAILY_SCHEDULED','MONTHLY_SUMMARY','NEGATIVE_STOCK_ALERT','DOUGH_EXPIRY_ALERT','LOW_BOX_ALERT','LOW_INGREDIENT_ALERT'))` |
| `business_date` | `DATE` | `NOT NULL` |
| `slot_key` | `VARCHAR(80)` | `NOT NULL` |
| `status` | `VARCHAR(15)` | `NOT NULL CHECK (status IN ('PENDING','SENT','FAILED'))` |
| `retry_count` | `INT` | `NOT NULL DEFAULT 0` |
| `telegram_message_id` | `VARCHAR(50)` | `NULL` |
| `error_detail` | `TEXT` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `sent_at` | `TIMESTAMPTZ` | `NULL` |

- **Restricción única obligatoria:** `CONSTRAINT uq_report_deliveries_type_date_slot UNIQUE (delivery_type, business_date, slot_key)`.

---

## 3. Reglas del *Scheduler* (Ciclo 60 s) e Idempotencia

### 3.1 Reclamo Atómico de Envíos y Política de Reintentos
1. Antes de enviar cualquier mensaje a Telegram, `ReportingRepository.claim_delivery(delivery_type, business_date, slot_key)`:
   - Intenta `INSERT INTO report_deliveries (...) VALUES (..., 'PENDING') ON CONFLICT (delivery_type, business_date, slot_key) DO NOTHING RETURNING *`.
   - Si ya existía en `SENT`, omite por completo.
   - Si existía en `FAILED` con `retry_count < 3` y han pasado `>= 5` minutos desde `created_at`, permite reintentar incrementando `retry_count` bajo bloqueo `FOR UPDATE`.
2. **Esquema determinista de `slot_key` para evitar spam cada 60 s:**
   - `DAILY_SCHEDULED`: `slot_code` de `report_schedules` (ej. `'CLOSING'`, `'MORNING'`, `'CUSTOM_1'`).
   - `MONTHLY_SUMMARY`: `'MONTH_YYYY_MM'` (ej. `'MONTH_2026_12'`, evaluado el día 1 del mes siguiente a la hora de apertura o `09:00` Lima).
   - `NEGATIVE_STOCK_ALERT`: `'BUCKET_' || FLOOR(EXTRACT(HOUR FROM local_time) / settings.negative_stock_alert_hours)` (produce como máximo 1 recordatorio por ventana de 6–8 h dentro del día operativo mientras persista cualquier `current_stock < 0` en masas, cajas o ingredientes con `tracks_stock = TRUE`).
   - `DOUGH_EXPIRY_ALERT`: `'EXPIRY_DAILY'` (1 alerta consolidada por `business_date` si existen lotes `ACTIVE` con `remaining_qty > 0 AND expires_at <= current_business_date` o que quedaron abiertos al reanudar de `store_pauses`).
   - `LOW_BOX_ALERT`: `'LOW_BOX_DAILY'` (1 alerta diaria cuando `0 <= box.current_stock <= box.min_stock_alert`).
   - `LOW_INGREDIENT_ALERT`: `'LOW_ING_' || ingredient_id` (1 alerta diaria por ingrediente con `tracks_stock = TRUE AND notify_low_stock = TRUE AND 0 <= current_stock <= min_stock_alert`).

### 3.2 Interacción con Modo Pausa, Días No Laborables, Franja Diurna y `AUTO_TIMEOUT`
1. **Modo Pausa activo (`store_pauses.ended_at IS NULL`):**
   - Silencia `DAILY_SCHEDULED` y las 4 alertas operativas de stock/vencimiento.
   - Solo permite evaluar `MONTHLY_SUMMARY` el día 1 si el mes anterior registró al menos 1 pedido o egreso.
2. **Día no laborable (`local_business_date.isoweekday() in settings.non_working_days`):**
   - Si **no** existe ninguna `store_session` ni pedidos/pagos/egresos en ese `business_date`, omite `DAILY_SCHEDULED`, alertas operativas y `AUTO_TIMEOUT`. Si la tienda sí se abrió manualmente o registró ventas ese día, opera normalmente.
3. **Franja horaria de alertas operativas:**
   - `NEGATIVE_STOCK_ALERT`, `DOUGH_EXPIRY_ALERT`, `LOW_BOX_ALERT` y `LOW_INGREDIENT_ALERT` se disparan **únicamente** cuando la hora local `America/Lima` está dentro del intervalo `[settings.reference_open_time, settings.reference_close_time]`.
4. **Disparo híbrido del slot `CLOSING` y autocierre `AUTO_TIMEOUT`:**
   - Caso A (cierre manual realizado): Si la última `store_session` del `business_date` tiene `close_type == 'MANUAL'` y `NOW() >= closed_at + post_close_grace_minutes` (sin otra sesión abierta posterior), reclama y envía `(DAILY_SCHEDULED, business_date, 'CLOSING')`.
   - Caso B (olvido de cierre manual): Al superarse el instante `reference_close_datetime(business_date) + post_close_grace_minutes`, si existe una `store_session` con `closed_at IS NULL` cuyo `business_date <= target_date`, la cierra automáticamente con `closed_at = NOW(), close_type = 'AUTO_TIMEOUT', closed_by = NULL`, audita `STORE_AUTO_CLOSED` (`source_channel = 'SYSTEM'`), emite WS `store.state_changed` y reclama `(DAILY_SCHEDULED, business_date, 'CLOSING')`. Si el reporte `'CLOSING'` ya había salido antes por Caso A, la restricción única impide cualquier reenvío.
5. **Mantenimiento efímero:** En cada ciclo purga filas de `mcp_pending_actions` con `expires_at < NOW() - INTERVAL '24 hours'` y tickets `/ws` expirados en memoria.

---

## 4. Contratos de Agregación SQL y Endpoints REST

### 4.1 Contenido Obligatorio de `DailyReportDTO` y `MonthlyReportDTO`
- **`GET /api/v1/reports/daily?business_date=YYYY-MM-DD`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`:
  - **Bloque Monetario (`payments.business_date == date AND status == 'ACTIVE'`, `expenses.business_date == date`):**
    `opening_cash_amount`, `sales_by_method` (`CASH`, `YAPE`, `BANK_TRANSFER`, `CARD`), `yape_verified_amount`, `yape_pending_amount`, `yape_change_given_total`, `expenses_by_method`, `expenses_total`, `expected_physical_cash`, `expected_net_yape`, `net_operating_balance` (`total_sales - expenses_total`).
  - **Bloque de Pendientes y Conciliación:**
    `pending_yape_list` (secuencial con `#order_number`, hora, monto), `unpaid_or_partial_orders` (`orders.business_date == date` en `PENDING | PARTIAL` con saldo pendiente), `available_resellable_items` (`status == 'AVAILABLE'`), `pending_invoice_reminders` (`BOLETA`/`FACTURA` en `PENDING`).
  - **Bloque Operativo y de Inventario (`orders.business_date == date`):**
    `completed_orders_count`, `pizzas_sold_by_size`, `internal_consumption_summary` (cantidad e ítems de `INTERNAL_CONSUMPTION`, `S/ 0.00`), `waste_summary` (informativo desde `waste_logs`), `dough_stocks_snapshot` (incluyendo lotes próximos a vencer o vencidos), `box_stocks_snapshot`, `tracked_ingredients_snapshot`.
- **`GET /api/v1/reports/monthly?year=2026&month=12`** (`OWNER`, `ADMIN`) -> `200 OK` (mismo método Python `ReportingService.get_monthly_report(session, year, month)` que consumirá `gonrod-mcp`):
  - `period` (`year`, `month`, `start_date`, `end_date`).
  - `financials` (agregado por `payments.business_date` `ACTIVE` y `expenses.business_date` dentro del mes): `gross_sales_before_discounts`, `discounts_granted_total`, `net_sales_collected`, `sales_by_method`, `yape_change_total`, `expenses_by_category`, `expenses_total`, `net_cashflow` (`net_sales_collected - expenses_total`).
  - `operations` (agregado por `orders.business_date` no cancelados dentro del mes): `total_orders`, `orders_by_type` (`DINE_IN`, `TAKEOUT`, `PICKUP`), `top_varieties`, `pizzas_by_size`, `half_and_half_count`, `internal_consumption_count`, `cancelled_orders_count`, `resellable_recovered_ vs_discarded`.
  - `daily_breakdown` (arreglo día por día del mes con `net_sales_collected`, `expenses_total`, `orders_count`, `was_paused`) para tabla imprimible en la PWA.
  - `real_hours_metrics` (calculado exclusivamente sobre `store_sessions` del mes con `close_type == 'MANUAL'` excluyendo `AUTO_TIMEOUT` y días en `store_pauses`: promedio de hora de apertura, cierre y duración).
  - `waste_informative_total` (conteo y costo estimado referencial de `waste_logs`, separado del flujo de caja).
- **`POST /api/v1/reports/telegram/send-daily`** (`OWNER`) -> `200 OK`: envío manual bajo demanda para una `business_date` usando `slot_key = 'MANUAL_' || uuid` sin interferir con el slot programado.

### 4.2 Cliente Telegram (`telegram_client.py`)
- Exclusivamente llamadas salientes `POST https://api.telegram.org/bot{token}/sendMessage` (`parse_mode="HTML"` o texto plano escapado, sin exponer el token en mensajes de excepción ni en logs). Prohibido registrar *webhooks* o ejecutar `getUpdates`.

## 5. Criterios de Aceptación Verificables (Checklist QA)
- [ ] Ejecutar 10 ciclos seguidos del *scheduler* en el mismo minuto o ventana horaria envía a lo sumo **1** mensaje por `(delivery_type, business_date, slot_key)`.
- [ ] Si la dueña cerró manualmente a las `22:00` (con `post_close_grace_minutes = 30`), el reporte `CLOSING` se envía a las `22:30` y cuando el reloj marca `reference_close_time + 30m` (`23:30`) no se envía un segundo reporte.
- [ ] Si olvidó cerrar tienda, en `reference_close_time + post_close_grace_minutes` la sesión abierta cambia a `close_type = 'AUTO_TIMEOUT'`, queda excluida de `real_hours_metrics` en el Reporte Mensual y el reporte `CLOSING` se envía una única vez.
- [ ] Con `store_pauses` activa o fuera de `[reference_open_time, reference_close_time]`, las alertas de stock negativo no envían mensajes a Telegram.
