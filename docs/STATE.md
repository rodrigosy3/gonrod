# Estado del Proyecto — gonrod

## Fase Actual
- **Fase:** Ejecución de Implementación por Roles en curso — Handoff `01` completado en rama `feature/01-core-auth-store` (siguiente en cola: Handoff `02`).

## Decisiones Cerradas y ADRs Congelados
- **Discovery y Dominio:** Cerrados en `docs/domain/project-brief.md` y gobernanza de herramientas en `docs/domain/skills-and-mcp-plan.md`.
- **`ADR-001` (`docs/adr/001-modular-monolith-single-worker.md`):** Monolito modular en proceso único (`uvicorn --workers 1`), FastMCP montado en `/mcp`, hub WebSocket y *scheduler* en memoria, proxy Decolecta (`LookupService`) accesible desde REST y MCP, y despliegue en Oracle Cloud + Caddy + backups cifrados vía `rclone` a Google Drive.
- **`ADR-002` (`docs/adr/002-tri-channel-auth-rbac-and-audit.md`):** JWT 60 min en memoria + Refresh Token rotativo en cookie `HttpOnly` (PWA), ticket efímero de 1 solo uso TTL 30 s en `/ws` (cero JWT en URL), PAT opaco SHA-256 + *kill switch* global en `/mcp`, RBAC estricto con candado `FOR UPDATE` de último `OWNER`, *soft delete* con `UNIQUE (LOWER(username)) WHERE deleted_at IS NULL` y `audit_logs` inmutable.
- **`ADR-003` (`docs/adr/003-mcp-risk-based-confirmation.md`):** Confirmación en el chat IA mediante `elicitation` nativo + *fallback* `prepare_* -> confirm_action` con `cooldown_until` y consumo atómico `used_at`; transición directa `READY`/`DELIVERED` solo ante 1 coincidencia exacta única en el turno activo.
- **`ADR-004` (`docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`):** Separación entre criterio de caja por `payments.business_date` (`status = 'ACTIVE'`) y criterio operativo de volumen por `orders.business_date`; identidad `ingreso_fisico_neto = amount + change_via_yape`; herencia sin duplicación de `opening_cash_amount`; `product_variants.price` como única fuente de verdad de precios; Mitad y Mitad Familiar al precio mayor; lotes FIFO no bloqueantes con estado directo `DEPLETED` al absorber déficit; stock extensible en gramos enteros para ingredientes (queso); y `resellable_items` unitario (1 fila = 1 pizza física) con `resold_order_item_id` único parcial y sin dependencia circular desde `order_items`.
- **`ADR-005` (`docs/adr/005-idempotent-scheduler-and-outbound-telegram.md`):** *Scheduler* híbrido idempotente sobre los 6 tipos en `report_deliveries`, franja diurna `[reference_open_time, reference_close_time]`, respeto a días no laborables y Modo Pausa, `AUTO_TIMEOUT` excluido de métricas reales y Telegram estrictamente saliente.
- **`ADR-006` (`docs/adr/006-realtime-pwa-and-css-thermal-printing.md`):** PWA instalable (Windows y Android) sincronizada por WebSockets, contingencia ligera de borradores en IndexedDB con `client_operation_id` e impresión térmica 58 mm exclusiva por CSS `@media print` (Comanda de Cocina sin precios y Nota de Cliente con descuento global y sello `PAGADO` / `PENDIENTE DE PAGO`; sin WebUSB ni QR en MVP).

## Cola de Tareas Pendientes (Handoffs Atómicos)
- [x] **01** — `docs/handoffs/01-backend-core-auth-and-store.md` (`backend`): Fundación backend, migración `0001`, Auth tri-canal, ticket `/ws`, RBAC, `audit_logs` y estado/ajustes de tienda.
- [ ] **02** — `docs/handoffs/02-backend-catalog-inventory-and-lookup.md` (`backend`): Migración `0002` + *seed*, catálogo normalizado, FIFO masas, cajas, queso en gramos, `waste_logs` y `LookupService` (Decolecta).
- [ ] **03** — `docs/handoffs/03-backend-orders-cash-and-reminders.md` (`backend`): Migración `0003`, pedidos (`DINE_IN`/`TAKEOUT`/`PICKUP`/`INTERNAL_CONSUMPTION`), Mitad y Mitad, `resellable_items` unitario, caja diaria por `payments.business_date` y recordatorios SUNAT.
- [ ] **04** — `docs/handoffs/04-backend-reporting-scheduler-and-telegram.md` (`backend`): Migración `0004`, reportes SQL deterministas diario/mensual, *scheduler* idempotente de 6 tipos y cliente Telegram saliente.
- [ ] **05** — `docs/handoffs/05-backend-mcp-server.md` (`backend`): Servidor `gonrod-mcp` en `/mcp`, autenticación PAT + *kill switch*, confirmación anti-alucinación y catálogo completo de herramientas.
- [ ] **06** — `docs/handoffs/06-frontend-foundation-auth-and-shell.md` (`frontend-ui`): Fundación PWA, Sistema de Diseño, auth en memoria + cookie `HttpOnly`, cliente `/ws` por ticket y *App Shell*.
- [ ] **07** — `docs/handoffs/07-frontend-pos-orders-and-printing.md` (`frontend-ui`): POS `< 3` interacciones, Mitad y Mitad, pool revendible, IndexedDB, buscador `#ticket` y 2 tickets 58 mm por CSS `@media print`.
- [ ] **08** — `docs/handoffs/08-frontend-cash-inventory-reports-and-settings.md` (`frontend-ui`): Cuadre diario/Yape, inventario FIFO/queso/cajas/mermas, recordatorios, Reporte Mensual imprimible A4 y Ajustes RBAC/PATs/auditoría.
- [ ] **09** — `docs/handoffs/09-devops-containers-deploy-and-backups.md` (`devops`): `Dockerfile*` (`--workers 1`), Docker Compose local/prod, Caddy HTTPS, backups cifrados `rclone` (10 copias), CI opcional, `README.md` y `docs/architecture/runbook.md`.
- [ ] **10** — `docs/handoffs/10-qa-integration-e2e-and-appsec.md` (`qa-auditor`): Auditoría adversarial, pruebas de integración PostgreSQL, flujo crítico E2E y compuerta AppSec.

## Notas de Implementación Acumuladas
- **Handoff 01 (`feature/01-core-auth-store`):**
  - Fundación `backend/` (`pyproject.toml`, `alembic.ini`) + migración `0001_core_auth_audit_store` con las 9 tablas base, índices únicos parciales (`uq_users_username_active`, `uq_store_sessions_single_open`, `uq_store_pauses_single_active`), `CHECK` constraints y *seeds* iniciales (`business_settings`, `report_schedules`).
  - Se incorporó `tzdata` en dependencias de producción y en `docs/reference/tech-stack.md` para garantizar disponibilidad de la base IANA (`America/Lima`) en `zoneinfo` sobre entornos Windows y contenedores mínimos.
  - `POST /api/v1/mcp-tokens` soporta campo opcional `"user_id"`: `OWNER` puede emitir PATs propios o delegados hacia roles subordinados activos (`ADMIN`, `CASHIER`, `WAITER`); `ADMIN` queda restringido a emisión sobre su propia cuenta (`403` en otro caso).
  - Verificación ejecutada: `ruff check backend tests migrations` limpio, `pytest tests/unit` con 14 pruebas aprobadas y compilación DDL `alembic -c backend/alembic.ini upgrade head --sql` validada (pendiente ejecución contra instancia PostgreSQL viva cuando el servicio local/contenedor esté levantado).
