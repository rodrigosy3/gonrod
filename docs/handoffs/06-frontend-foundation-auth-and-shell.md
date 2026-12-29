# Handoff 06 — Frontend: Fundación PWA, Sistema de Diseño, Auth en Memoria, WebSocket por Ticket y App Shell

- **Rol asignado:** `frontend-ui` (`.agents/roles/frontend-ui.md`)
- **Dependencias de contrato:** Consume contratos definidos en `docs/handoffs/01-backend-core-auth-and-store.md` y `docs/handoffs/02-backend-catalog-inventory-and-lookup.md` (puede ejecutarse en paralelo al backend activando `VITE_USE_MOCKS=true`)
- **ADRs aplicables:** `docs/adr/002-tri-channel-auth-rbac-and-audit.md`, `docs/adr/006-realtime-pwa-and-css-thermal-printing.md`

## 1. Objetivo y Alcance
Inicializar la PWA instalable en `frontend/` (`React` + `Vite` + `TypeScript` + `Tailwind CSS` + `vite-plugin-pwa`), ejecutar la auditoría inicial del Sistema de Diseño según `.agents/roles/frontend-ui.md` Sec. 4, construir la capa de clientes HTTP tipados con Access Token JWT en memoria y rotación silenciosa por cookie `HttpOnly`, implementar el cliente WebSocket autenticado por ticket efímero de un solo uso (`/ws` sin JWT en URL) y desarrollar el *App Shell* responsivo con control no bloqueante de apertura/cierre de tienda, indicador de Modo Pausa, *badges* sutiles en vivo y gestión de sesiones por dispositivo.

### Archivos dentro de alcance
- `.env.example` (sección `FRONTEND` con `VITE_API_BASE_URL=/api/v1`, `VITE_WS_URL=/ws`, `VITE_USE_MOCKS=false`)
- `AGENTS.md` (exclusivamente la subsección de **Sistema de Diseño / UI** tras validación con el usuario, según `.agents/roles/frontend-ui.md` Sec. 3 y 4)
- `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`
- `frontend/public/` (iconos PWA Windows/Android y manifiesto)
- `frontend/src/api/` (`httpClient.ts`, `authApi.ts`, `storeApi.ts`, `types.ts`, `mocks/`)
- `frontend/src/realtime/` (`wsClient.ts`, `useRealtimeEvents.ts`)
- `frontend/src/components/ui/` (primitivas accesibles, `ThemeToggle.tsx`, wrappers de 4 estados: `LoadingState`, `EmptyState`, `ErrorRetryState`)
- `frontend/src/features/auth/` (`LoginPage.tsx`, `DeviceSessionsPanel.tsx`, `AuthContext.tsx`, `RequireRole.tsx`)
- `frontend/src/features/store-status/` (`AppShell.tsx`, `StoreOpenCloseButton.tsx`, `StorePauseBadge.tsx`, `StockAlertBadges.tsx`)
- `tests/ui/test_auth_and_shell.test.tsx`

> **Compuertas obligatorias antes de codificar:**
> 1. **Sistema de Diseño (`.agents/roles/frontend-ui.md` Sec. 4):** Presentar cuestionario cerrado breve (paleta clara/oscura de alto contraste, tipografía, densidad táctil para mostrador/móvil) y registrar la guía aprobada en `AGENTS.md`.
> 2. **Dependencias (`AGENTS.md` Sec. 4):** Proponer los paquetes exactos de `package.json` con justificación antes de instalarlos y actualizar `docs/reference/tech-stack.md` si se agregan librerías nuevas aprobadas.

---

## 2. Contratos Técnicos Consumidos y Reglas de Seguridad UI

### 2.1 Autenticación en Memoria y Prohibición de *Fallbacks* Silenciosos
- **Cero tokens en almacenamiento persistente:** El `access_token` (60 min) vive únicamente en memoria de ejecución JS. Al recargar la PWA o recibir un `401 UNAUTHORIZED`, `httpClient.ts` ejecuta una única petición en cola (`single-flight`) a `POST /api/v1/auth/refresh` (`credentials: 'include'`) para obtener un nuevo `access_token`. Si `refresh` responde `401`/`403`, limpia estado y redirige a `/login`.
- **Aislamiento de *Mocks*:** Los datos simulados en `frontend/src/api/mocks/` solo pueden inyectarse cuando `import.meta.env.VITE_USE_MOCKS === 'true'`. Queda estrictamente prohibido responder con *mocks* si falla una petición real contra el backend.

### 2.2 Conexión Segura a WebSocket (`/ws`)
1. Solicitar ticket efímero autenticado: `POST /api/v1/auth/ws-ticket` -> `{"ticket": "...", "expires_in": 30}`.
2. Abrir `WebSocket` hacia `wss://<host>/ws?ticket=<ticket>` (en entorno local sin TLS: `ws://...`). **Prohibido** concatenar el `access_token` JWT en la URL.
3. Ante desconexión, aplicar reconexión con *backoff* exponencial (`1s, 2s, 4s, 8s, max 30s` con *jitter*), solicitando siempre un **nuevo** `ws-ticket` antes de cada intento (cada ticket es de 1 solo uso).
4. Despachar eventos entrantes (`store.state_changed`, `stock.updated`, `order.created`, `order.updated`, `cash.updated`, `resellable.updated`) para invalidar/hidratar el estado de las vistas activas sin recargar la página.

### 2.3 *App Shell*, Apertura/Cierre No Bloqueante y *Badges* Sutiles
- **Navegación filtrada por rol RBAC:**
  - `WAITER`: `Pedidos / POS`, `Tablero #Ticket` y `Sesiones de mi cuenta`.
  - `CASHIER`: lo anterior + `Cuadre y Egresos`, `Inventario y Mermas`, `Recordatorios SUNAT`.
  - `ADMIN` y `OWNER`: lo anterior + `Reporte Mensual` y `Ajustes y Usuarios`.
- **Botón prominente `"Abrir tienda / Cerrar tienda"` (`OWNER`, `ADMIN`, `CASHIER`; solo indicador de lectura para `WAITER`):**
  - Al pulsar `"Abrir tienda"`, muestra modal conciso con el campo `Fondo inicial de caja chica (S/)` precargado con `suggested_opening_cash` de `GET /api/v1/store/status` y envía `POST /api/v1/store/sessions/open`.
  - Al pulsar `"Cerrar tienda"`, confirma cierre manual vía `POST /api/v1/store/sessions/close` sin bloquear la pantalla de POS.
- **Ausencia de bandeja de notificaciones:** Prohibido implementar campana o centro de notificaciones acumuladas. Mostrar únicamente *badges* sutiles de estado vivo:
  - *Badge* `"Cerrado temporalmente (Modo Pausa)"` cuando `is_paused == true`.
  - *Badge* sutil en navegación/cabecera cuando `badges.has_negative_stock`, `badges.has_expired_dough_batches` o `badges.has_low_stock` de `GET /api/v1/inventory/summary` sea `true` (desapareciendo en vivo por WebSocket apenas se regularice).

## 3. Criterios de Aceptación Verificables (Checklist QA)
- [ ] La PWA expone `manifest.webmanifest` válido e instalable como aplicación independiente en Windows y Android.
- [ ] `localStorage` y `sessionStorage` nunca almacenan `access_token` ni `refresh_token` (solo preferencia visual de tema claro/oscuro).
- [ ] El cliente `/ws` consume tickets efímeros de un solo uso y jamás envía un JWT en query string.
- [ ] Todas las vistas implementan explícitamente los 4 estados (**Carga**, **Vacío**, **Error** con botón Reintentar, **Éxito**) y respetan HTML semántico, etiquetas `label` y navegación por teclado.
