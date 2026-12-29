# ADR-002: Autenticación Tri-Canal sin Secretos en URL, RBAC Estricto y `audit_logs` Inmutable

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Sistemas (Seguridad) y Aplicación

## 1. Contexto
`gonrod` atiende tres canales de entrada con capacidades técnicas distintas:
1. **Navegador / PWA instalable (HTTP REST):** Soporta almacenamiento en memoria y cookies `HttpOnly`, pero requiere sesiones prolongadas sin relogin diario y con revocación inmediata por dispositivo.
2. **Canal en tiempo real (`/ws` WebSocket):** La API nativa `WebSocket` de los navegadores no permite adjuntar encabezados arbitrarios `Authorization: Bearer`, y enviar un JWT de 60 minutos en el *query string* (`?token=...`) expondría credenciales activas en logs de acceso de Caddy, historiales o trazas de red.
3. **Clientes MCP externos (`/mcp`):** No gestionan cookies de navegador ni flujos propietarios de rotación `/auth/refresh`; requieren autenticación estándar por encabezado `Authorization: Bearer` sin violar la prohibición del proyecto sobre JWTs perpetuos sin estado.

Adicionalmente, el negocio opera desde el MVP con múltiples roles (`OWNER`, `ADMIN`, `CASHIER`, `WAITER`, reservando `CUSTOMER`) y exige trazabilidad forense de toda acción sensible sin romper claves foráneas históricas cuando se da de baja a un usuario.

## 2. Decisión
1. **Canal PWA REST:** Emitir un Access Token JWT de **60 minutos** mantenido exclusivamente en memoria del cliente + un Refresh Token opaco rotativo de larga duración almacenado como hash SHA-256 en `refresh_tokens` y transportado en cookie `HttpOnly; Secure; SameSite=Lax` (restringida a la ruta `/api/v1/auth`). Soportar revocación selectiva por sesión/dispositivo.
2. **Canal WebSocket (`/ws`):** Prohibir estrictamente el envío de JWTs en *query string*. Implementar un endpoint autenticado `POST /api/v1/auth/ws-ticket` que emite un **ticket opaco efímero de un solo uso** almacenado en memoria (`ws_tickets.py`, TTL de 30 segundos, vinculado a `user_id` y `role`), consumido y eliminado atómicamente durante el *handshake* de `/ws?ticket=<opaque_ticket>` (con soporte alternativo de autenticación en el primer cuadro JSON sobre WSS dentro de 5 segundos).
3. **Canal MCP (`/mcp`):** Autenticar mediante Personal Access Tokens opacos con prefijo identificable (`gonrod_pat_...`), mostrados en texto plano una única vez al crearse y persistidos únicamente como hash SHA-256 en `mcp_api_tokens` (vinculados a `user_id`, auditando `last_used_at`, con expiración opcional y revocación inmediata). Incorporar un interruptor global `business_settings.mcp_enabled` (*kill switch*) que rechaza instantáneamente todo tráfico en `/mcp` cuando está en `false`.
4. **RBAC estricto y *soft delete* de usuarios:**
   - Definir índice único parcial `UNIQUE (username) WHERE deleted_at IS NULL` en `users` para preservar integridad referencial histórica en pedidos, caja y auditoría tras eliminar cuentas.
   - `OWNER`: control total; puede crear cuentas `OWNER` e inferiores y eliminar cuentas (incluida la propia) únicamente bajo bloqueo pesimista (`SELECT id FROM users WHERE role = 'OWNER' AND is_active = TRUE AND deleted_at IS NULL FOR UPDATE`) que compruebe que permanecerá al menos **1 `OWNER` activo**.
   - `ADMIN`: solo puede crear y editar cuentas `CASHIER` y `WAITER`; tiene estrictamente prohibido eliminar cuentas o registros del sistema y prohibido crear, editar o alterar credenciales/tokens de cuentas `OWNER` o `ADMIN`.
   - `CASHIER` y `WAITER`: operación acotada sin gestión de usuarios ni acceso a reportes mensuales financieros o `audit_logs` (`WAITER` limitado a toma de pedidos, consulta de stock/pool, `#ticket`, impresión y avance operativo `READY`/`DELIVERED`).
   - `CUSTOMER`: bloqueado con `403 Forbidden` en todos los flujos de autenticación y endpoints del MVP.
5. **Bitácora inmutable (`audit_logs`):** Tabla *append-only* (sin endpoints ni métodos de actualización o borrado) que persiste dentro de la misma transacción `actor_user_id`, `actor_username`, `actor_role`, `source_channel` (`PWA | MCP | SYSTEM`), `action`, `entity_type`, `entity_id` y `details` (`JSONB`).

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Compatibilidad directa con cualquier cliente MCP compatible con HTTP Bearer sin construir un servidor OAuth 2.1 completo, conservando estado revocable en BD.
  - Eliminación de fugas de JWT en URLs y logs de proxy reverso al abrir conexiones WebSocket.
  - Protección matemática contra el bloqueo accidental del negocio por eliminación del único `OWNER` y trazabilidad completa de mutaciones administrativas, financieras y de inventario.
- **Qué se sacrifica:**
  - Una petición HTTP ligera adicional (`POST /api/v1/auth/ws-ticket`) antes de establecer o reconectar el WebSocket.
  - Los PATs de MCP no rotan automáticamente cada hora; su seguridad descansa en TLS obligatorio (Caddy), entropía criptográfica (256 bits), revocación en 1 clic y el *kill switch* global.

## 4. Consecuencias e Invariantes
- Ningún controlador o middleware puede registrar encabezados `Authorization`, cookies ni tokens en claro en `stdout`/`stderr` ni en `audit_logs.details`.
- Al desactivar o aplicar *soft delete* (`deleted_at = NOW()`, `is_active = FALSE`) a un usuario, la misma transacción debe revocar todos sus `refresh_tokens` y `mcp_api_tokens` activos y desconectar sus sesiones WebSocket abiertas.
