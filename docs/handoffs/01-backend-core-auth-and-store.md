# Handoff 01 — Backend: Fundación, Esquema Base, Auth Tri-Canal, RBAC, Auditoría y Estado de Tienda

- **Rol asignado:** `backend` (`.agents/roles/backend.md`)
- **Dependencias previas:** Ninguna (primer bloque de implementación)
- **ADRs aplicables:** `docs/adr/001-modular-monolith-single-worker.md`, `docs/adr/002-tri-channel-auth-rbac-and-audit.md`, `docs/adr/004-accounting-fifo-inventory-and-resellable-pool.md`

## 1. Objetivo y Alcance
Construir el cimiento del monolito modular en `backend/`, la configuración inicial de migraciones con Alembic en `migrations/` (`0001_core_auth_audit_store`), el manejador global de excepciones, el cálculo determinista de `business_date`, el hub WebSocket autenticado por ticket efímero (`/ws`), la bitácora inmutable `audit_logs`, el módulo completo de autenticación/RBAC/PATs y el módulo de estado/ajustes de tienda (`store`).

### Archivos dentro de alcance
- `.env.example` (secciones `APP`, `DATABASE`, `SECURITY`, `BOOTSTRAP_OWNER`)
- `backend/pyproject.toml`, `backend/alembic.ini` (`script_location = ../migrations`)
- `migrations/env.py`, `migrations/versions/0001_core_auth_audit_store.py`
- `backend/app/main.py`
- `backend/app/core/` (`config.py`, `database.py`, `security.py`, `exceptions.py`, `time_utils.py`, `logging.py`, `ws_tickets.py`)
- `backend/app/realtime/ws_manager.py`
- `backend/app/modules/audit/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- `backend/app/modules/auth/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`, `dependencies.py`)
- `backend/app/modules/store/` (`models.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`)
- `tests/unit/test_auth_rbac.py`, `tests/unit/test_time_and_store.py`, `tests/unit/test_ws_tickets.py`

> **Compuerta de dependencias (`AGENTS.md` Sec. 4):** Antes de instalar paquetes Python, propón al usuario la lista exacta con versión sugerida (`fastapi`, `uvicorn[standard]`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `pydantic-settings`, `pyjwt`, `pwdlib[argon2]` o `argon2-cffi`, `httpx`, `fastmcp`, `pytest`, `pytest-asyncio`, `ruff`) justificando su elección y actualiza `docs/reference/tech-stack.md` únicamente tras su aprobación explícita.

---

## 2. Contrato de Base de Datos (Migración `0001_core_auth_audit_store`)

### 2.1 Tabla `users`
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `username` | `VARCHAR(50)` | `NOT NULL` |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` |
| `full_name` | `VARCHAR(120)` | `NOT NULL` |
| `role` | `VARCHAR(20)` | `NOT NULL CHECK (role IN ('OWNER','ADMIN','CASHIER','WAITER','CUSTOMER'))` |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` |
| `deleted_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

- **Índice único parcial obligatorio:** `CREATE UNIQUE INDEX uq_users_username_active ON users (LOWER(username)) WHERE deleted_at IS NULL;` (prohibido `UNIQUE` global sobre `username` para permitir reutilizar nombres tras *soft delete*).

### 2.2 Tabla `refresh_tokens`
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id)` |
| `token_hash` | `VARCHAR(64)` | `NOT NULL UNIQUE` (SHA-256 hex) |
| `replaced_by_id` | `UUID` | `NULL REFERENCES refresh_tokens(id)` |
| `device_label` | `VARCHAR(150)` | `NOT NULL` |
| `ip_address` | `VARCHAR(45)` | `NULL` |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 2.3 Tabla `mcp_api_tokens`
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id)` |
| `label` | `VARCHAR(100)` | `NOT NULL` |
| `token_prefix` | `VARCHAR(20)` | `NOT NULL` (ej. `gonrod_pat_a1b2`) |
| `token_hash` | `VARCHAR(64)` | `NOT NULL UNIQUE` (SHA-256 hex) |
| `last_used_at` | `TIMESTAMPTZ` | `NULL` |
| `expires_at` | `TIMESTAMPTZ` | `NULL` |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 2.4 Tabla `mcp_pending_actions`
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id)` |
| `mcp_token_id` | `UUID` | `NOT NULL REFERENCES mcp_api_tokens(id)` |
| `action_type` | `VARCHAR(60)` | `NOT NULL` |
| `payload` | `JSONB` | `NOT NULL` |
| `preview_summary` | `TEXT` | `NOT NULL` |
| `cooldown_until` | `TIMESTAMPTZ` | `NOT NULL` |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` |
| `used_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 2.5 Tabla `audit_logs` (Inmutable / *Append-Only*)
| Columna | Tipo PostgreSQL | Restricciones |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` |
| `actor_user_id` | `UUID` | `NULL REFERENCES users(id)` (`NULL` cuando `source_channel = 'SYSTEM'`) |
| `actor_username` | `VARCHAR(50)` | `NOT NULL` |
| `actor_role` | `VARCHAR(20)` | `NOT NULL` |
| `source_channel` | `VARCHAR(15)` | `NOT NULL CHECK (source_channel IN ('PWA','MCP','SYSTEM'))` |
| `action` | `VARCHAR(80)` | `NOT NULL` |
| `entity_type` | `VARCHAR(50)` | `NOT NULL` |
| `entity_id` | `VARCHAR(64)` | `NOT NULL` |
| `details` | `JSONB` | `NOT NULL DEFAULT '{}'::jsonb` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

- Índice: `CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at DESC);`. Prohibido implementar métodos `update` o `delete` en `AuditRepository`.

### 2.6 Tablas `business_settings`, `report_schedules`, `store_sessions` y `store_pauses`
- **`business_settings`:**
  - `id INT PRIMARY KEY CHECK (id = 1)`
  - `timezone VARCHAR(50) NOT NULL DEFAULT 'America/Lima'`
  - `business_day_cutoff_time TIME NOT NULL DEFAULT '02:00:00'`
  - `reference_open_time TIME NOT NULL DEFAULT '16:00:00'`
  - `reference_close_time TIME NOT NULL DEFAULT '23:00:00'`
  - `post_close_grace_minutes INT NOT NULL DEFAULT 30 CHECK (post_close_grace_minutes >= 0)`
  - `non_working_days JSONB NOT NULL DEFAULT '[]'::jsonb` (arreglo de enteros ISO `1..7`, lunes=1, domingo=7)
  - `default_opening_cash NUMERIC(10,2) NOT NULL DEFAULT 50.00 CHECK (default_opening_cash >= 0)`
  - `dough_shelf_life_days INT NOT NULL DEFAULT 3 CHECK (dough_shelf_life_days >= 1)`
  - `telegram_reports_enabled BOOLEAN NOT NULL DEFAULT TRUE`
  - `negative_stock_alert_hours INT NOT NULL DEFAULT 6 CHECK (negative_stock_alert_hours BETWEEN 1 AND 24)`
  - `mcp_enabled BOOLEAN NOT NULL DEFAULT TRUE`
  - `mcp_confirm_cooldown_seconds INT NOT NULL DEFAULT 4 CHECK (mcp_confirm_cooldown_seconds BETWEEN 1 AND 60)`
  - `updated_by UUID NULL REFERENCES users(id)`
  - `updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - *Seed* inicial en migración: fila `id = 1` con valores por defecto.
- **`report_schedules`:**
  - `id UUID PRIMARY KEY`, `slot_code VARCHAR(40) NOT NULL UNIQUE`, `trigger_mode VARCHAR(20) NOT NULL CHECK (trigger_mode IN ('HYBRID_CLOSE','FIXED_TIME'))`, `scheduled_time TIME NULL`, `report_scope VARCHAR(20) NOT NULL CHECK (report_scope IN ('CURRENT_DAY','PREVIOUS_DAY'))`, `is_active BOOLEAN NOT NULL DEFAULT TRUE`.
  - *Seed* inicial: fila `slot_code = 'CLOSING'` (`HYBRID_CLOSE`, `CURRENT_DAY`, `is_active = TRUE`) y fila `slot_code = 'MORNING'` (`FIXED_TIME`, `08:00:00`, `PREVIOUS_DAY`, `is_active = FALSE`).
- **`store_sessions`:**
  - `id UUID PRIMARY KEY`, `business_date DATE NOT NULL`, `opening_cash_amount NUMERIC(10,2) NOT NULL CHECK (opening_cash_amount >= 0)`, `opened_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `opened_by UUID NOT NULL REFERENCES users(id)`, `closed_at TIMESTAMPTZ NULL`, `closed_by UUID NULL REFERENCES users(id)`, `close_type VARCHAR(20) NULL CHECK (close_type IN ('MANUAL','AUTO_TIMEOUT'))`, `notes TEXT NULL`.
  - Índice único parcial: `CREATE UNIQUE INDEX uq_store_sessions_single_open ON store_sessions ((1)) WHERE closed_at IS NULL;`.
- **`store_pauses`:**
  - `id UUID PRIMARY KEY`, `started_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `ended_at TIMESTAMPTZ NULL`, `reason VARCHAR(255) NULL`, `started_by UUID NOT NULL REFERENCES users(id)`, `ended_by UUID NULL REFERENCES users(id)`.
  - Índice único parcial: `CREATE UNIQUE INDEX uq_store_pauses_single_active ON store_pauses ((1)) WHERE ended_at IS NULL;`.

---

## 3. Contratos Exactos de API REST y WebSocket

### 3.1 Envoltorio Global de Errores (`Global Exception Handler`)
Toda respuesta `4xx`/`5xx` devuelve JSON con esta estructura exacta (registrando la traza completa en `stdout`/`stderr` sin exponerla al cliente):
```json
{
  "error": {
    "code": "UNAUTHORIZED | FORBIDDEN | NOT_FOUND | CONFLICT | VALIDATION_ERROR | INTERNAL_ERROR",
    "message": "Descripción segura en español",
    "details": null
  }
}
```

### 3.2 Salud, Autenticación y Sesiones
- **`GET /api/v1/health`** (público) -> `200 OK`: `{"status": "ok", "db": "connected"}` (`503` si falla `SELECT 1`).
- **`POST /api/v1/auth/login`** (público)
  - Entrada: `{"username": "string", "password": "string", "device_label": "Laptop Caja"}`
  - Regla: Si `user.role == 'CUSTOMER'` o `!user.is_active` o `user.deleted_at != NULL` -> `403 FORBIDDEN` / `401 UNAUTHORIZED`.
  - Salida `200 OK`: fija cookie `gonrod_refresh_token` (`HttpOnly; Secure` en prod, `SameSite=Lax`, `Path=/api/v1/auth`, `Max-Age=2592000`) y cuerpo:
    ```json
    {
      "access_token": "eyJ...",
      "token_type": "bearer",
      "expires_in": 3600,
      "user": {"id": "uuid", "username": "owner", "full_name": "Nombre", "role": "OWNER"}
    }
    ```
- **`POST /api/v1/auth/refresh`** (lee cookie `gonrod_refresh_token`)
  - Regla: Rotación estricta en BD; si se presenta un token ya rotado (`replaced_by_id != NULL`), revoca toda la cadena por sospecha de robo y responde `401`.
  - Salida `200 OK`: nueva cookie `gonrod_refresh_token` + mismo cuerpo JSON que `login`.
- **`POST /api/v1/auth/logout`** -> `204 No Content` (revoca token de la cookie y limpia cookie).
- **`GET /api/v1/auth/sessions`** (Bearer JWT) -> `200 OK`: lista sesiones activas del usuario autenticado (`id`, `device_label`, `ip_address`, `created_at`, `expires_at`, `is_current`).
- **`DELETE /api/v1/auth/sessions/{session_id}`** (Bearer JWT) -> `204 No Content` (revoca sesión propia).
- **`POST /api/v1/auth/ws-ticket`** (Bearer JWT) -> `201 Created`: `{"ticket": "opaque_random_urlsafe_32b", "expires_in": 30}`.

### 3.3 WebSocket `/ws`
- Conexión vía `wss://<host>/ws?ticket=<opaque_ticket>` (o primer mensaje `{"type": "auth", "ticket": "..."}` en `<= 5 s`).
- **Prohibición dura:** Si el query string contiene `?token=` o un JWT (`eyJ...`), rechazar cierre `1008 Policy Violation` sin registrar el valor en logs.
- El ticket se elimina de memoria (`ws_tickets.py`) en el instante de consumirse (1 solo uso, TTL 30 s).
- Formato estándar de emisión *post-commit*:
  ```json
  {
    "event": "store.state_changed",
    "timestamp": "2026-12-28T16:05:00-05:00",
    "business_date": "2026-12-28",
    "data": {"is_open": true, "is_paused": false, "active_session_id": "uuid"}
  }
  ```

### 3.4 Gestión de Usuarios y PATs MCP
- **`GET /api/v1/users`** (`OWNER`, `ADMIN`) -> `200 OK`: lista usuarios con `deleted_at IS NULL`.
- **`POST /api/v1/users`** (`OWNER`, `ADMIN`) -> `201 Created`
  - Entrada: `{"username": "string", "password": "string", "full_name": "string", "role": "OWNER|ADMIN|CASHIER|WAITER"}`
  - Reglas RBAC: `CUSTOMER` rechazado (`422`); `ADMIN` solo puede crear `CASHIER` o `WAITER` (intentar `OWNER`/`ADMIN` -> `403 FORBIDDEN`). Registra `USER_CREATED` en `audit_logs`.
- **`PATCH /api/v1/users/{user_id}`** (`OWNER`, `ADMIN`) -> `200 OK`
  - Entrada: `{"full_name"?: "string", "role"?: "string", "password"?: "string", "is_active"?: true}`
  - Reglas RBAC: `ADMIN` recibe `403` si el usuario objetivo es `OWNER`/`ADMIN` o si intenta promover a `OWNER`/`ADMIN` o si intenta desactivar al único `OWNER`. Si `is_active` pasa a `false`, revoca todos sus `refresh_tokens` y `mcp_api_tokens`.
- **`DELETE /api/v1/users/{user_id}`** (exclusivo `OWNER`; `ADMIN` -> `403 FORBIDDEN`) -> `204 No Content`
  - Regla de candado: Ejecutar `SELECT id FROM users WHERE role = 'OWNER' AND is_active = TRUE AND deleted_at IS NULL FOR UPDATE`. Si el objetivo es el último `OWNER` activo, abortar con `409 CONFLICT`. Si quedan otros `OWNER` activos, aplicar *soft delete* (`deleted_at = NOW(), is_active = FALSE`), revocar todos sus tokens/sesiones, cerrar sus conexiones `/ws` y registrar `USER_DELETED` en `audit_logs`.
- **`GET /api/v1/mcp-tokens`** (`OWNER` ve todos; `ADMIN` ve solo los suyos) -> `200 OK`.
- **`POST /api/v1/mcp-tokens`** (`OWNER`, `ADMIN`) -> `201 Created`
  - Entrada: `{"label": "Asistente Móvil", "expires_in_days": 90}` (`expires_in_days` opcional/`null`).
  - Salida: `{"id": "uuid", "label": "...", "token_prefix": "gonrod_pat_xxxx", "plain_token": "gonrod_pat_<43_chars>", "expires_at": "..."}` (única vez que se expone `plain_token`). Audita `MCP_TOKEN_CREATED`.
- **`DELETE /api/v1/mcp-tokens/{token_id}`** (`OWNER` cualquiera; `ADMIN` solo propios) -> `204 No Content` (`revoked_at = NOW()`, audita `MCP_TOKEN_REVOKED`).

### 3.5 Estado de Tienda, Ajustes, Horarios de Reporte y Auditoría
- **`GET /api/v1/store/status`** (todo rol autenticado activo) -> `200 OK`:
  ```json
  {
    "business_date": "2026-12-28",
    "is_open": true,
    "active_session": {"id": "uuid", "opened_at": "...", "opening_cash_amount": "50.00"},
    "suggested_opening_cash": "50.00",
    "is_paused": false,
    "active_pause": null,
    "is_non_working_day": false,
    "mcp_enabled": true
  }
  ```
  - Regla de `suggested_opening_cash`: Si ya existió una sesión previa en el mismo `business_date`, devuelve el `opening_cash_amount` de la **primera** sesión del día; si es la primera apertura del `business_date`, devuelve `business_settings.default_opening_cash`.
- **`POST /api/v1/store/sessions/open`** (`OWNER`, `ADMIN`, `CASHIER`) -> `201 Created`
  - Entrada: `{"opening_cash_amount"?: "50.00", "notes"?: "string"}` (si `opening_cash_amount` se omite, aplica la regla de herencia de la primera sesión del `business_date` o `default_opening_cash`). Si ya hay sesión abierta -> `409 CONFLICT`. Audita `STORE_OPENED` y emite WS `store.state_changed`.
- **`POST /api/v1/store/sessions/close`** (`OWNER`, `ADMIN`, `CASHIER`) -> `200 OK`
  - Entrada: `{"notes"?: "string"}`. Fija `closed_at = NOW(), close_type = 'MANUAL', closed_by = current_user.id`. Audita `STORE_CLOSED` y emite WS `store.state_changed`.
- **`POST /api/v1/store/pauses/start`** (`OWNER`, `ADMIN`) -> `201 Created` (`{"reason"?: "string"}`). Audita `STORE_PAUSE_STARTED` y emite WS `store.state_changed`.
- **`POST /api/v1/store/pauses/resume`** (`OWNER`, `ADMIN`) -> `200 OK`. Fija `ended_at = NOW()`. Audita `STORE_PAUSE_RESUMED` y emite WS `store.state_changed`.
- **`GET /api/v1/store/settings`** (autenticado) y **`PUT /api/v1/store/settings`** (`OWNER`, `ADMIN`; solo `OWNER` puede alterar `mcp_enabled`) -> `200 OK`. Audita `SETTINGS_UPDATED`.
- **`GET /api/v1/store/report-schedules`** y **`PUT /api/v1/store/report-schedules`** (`OWNER`, `ADMIN`) -> `200 OK`.
- **`GET /api/v1/audit-logs?limit=50&offset=0&action=...`** (`OWNER`, `ADMIN`) -> `200 OK`.

---

## 4. Bootstrap Inicial y Casos Borde
- **Bootstrap del primer `OWNER`:** En el arranque (`lifespan`), si `SELECT COUNT(*) FROM users WHERE role = 'OWNER' AND deleted_at IS NULL` es `0` y existen `BOOTSTRAP_OWNER_USERNAME` y `BOOTSTRAP_OWNER_PASSWORD` en variables de entorno, crea el primer `OWNER` de forma idempotente y lo registra en `audit_logs` con `source_channel = 'SYSTEM'`.
- **Cálculo de `business_date`:** `compute_business_date(dt_utc, timezone='America/Lima', cutoff=time(2,0))` convierte `dt_utc` a hora local Lima, resta `cutoff` (ej. `01:30 AM` del martes menos `2h` cae en lunes) y extrae `.date()`.

## 5. Criterios de Aceptación Verificables (Checklist QA)
- [ ] `alembic upgrade head` crea las 9 tablas con todos sus `CHECK` e índices únicos parciales sin usar `create_all`.
- [ ] Un usuario con rol `CUSTOMER` recibe `403` al intentar autenticarse.
- [ ] `ADMIN` puede crear `CASHIER`/`WAITER`, pero recibe `403` al intentar crear/editar `OWNER` o `ADMIN` o al invocar `DELETE /api/v1/users/{id}`.
- [ ] `OWNER` no puede eliminarse a sí mismo si es el único `OWNER` activo (`409 CONFLICT`), pero sí puede eliminarse si existe un segundo `OWNER` activo, preservándose su fila con `deleted_at != NULL` y revocando sus sesiones.
- [ ] Reabrir tienda por segunda vez en el mismo `business_date` hereda por defecto el `opening_cash_amount` de la primera sesión del día sin duplicarlo.
- [ ] `/ws` rechaza conexiones sin ticket válido, rechaza reuso de un mismo ticket por segunda vez y rechaza JWT en query string.
