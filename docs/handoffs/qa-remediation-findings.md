# Reporte Consolidado de Auditoría QA y AppSec — Handoff 10

- **Rol auditor:** `qa-auditor` (`.agents/roles/qa-auditor.md`)
- **Rama auditada:** `feature/10-qa-integration-e2e` (desde `dev`)
- **Alcance:** Fase A (Auditoría Funcional, Integración PostgreSQL 16 y E2E Playwright) + Fase B (Auditoría Profunda AppSec) contra contratos `docs/handoffs/01` al `10` y `docs/adr/001` al `006`.
- **Veredicto Consolidado:** **`BLOQUEADO`** (`4` hallazgos **Altos / Bloqueantes**, `2` **Medios / No bloqueantes**, `1` **Bajo / No bloqueante**).

---

## 1. Resumen Ejecutivo y Matriz de Verificación

### 1.1 Resumen de Hallazgos por Rol Responsable

| Rol responsable | Bloqueantes (Crítico / Alto) | No bloqueantes (Medio / Bajo) | IDs asignados |
|---|---:|---:|---|
| `backend` | 2 (`Alto`) | 1 (`Bajo`) | `QA-03`, `QA-04`, `QA-07` *(+ seguimiento `playwright`)* |
| `frontend-ui` | 1 (`Alto`) | 1 (`Medio`) | `QA-02`, `QA-05` |
| `devops` | 1 (`Alto`) | 1 (`Medio`) | `QA-01`, `QA-06` *(+ seguimiento `playwright`)* |
| **Total** | **4 Bloqueantes** | **3 No bloqueantes** | **`QA-01` al `QA-07`** |

### 1.2 Estado de Suites Automatizadas y Controles Verificados en Verde
- **Unitarias Backend (`pytest tests/unit -q`):** `96 passed`.
- **Unitarias/Componentes Frontend (`npm --prefix frontend test`):** `23 passed`.
- **Integración PostgreSQL 16 + AppSec (`tests/integration/` sobre BD aislada `gonrod_test` migrada con `alembic upgrade head`):** `16 passed`, `5 failed` (correspondientes exactamente a las 5 pruebas rojas de reproducción `QA-01`, `QA-03`, `QA-04`, `QA-06` y `QA-07`).
  - **Controles AppSec verificados satisfactoriamente en verde:**
    - Rotación de `refresh_token` (`T1 -> T2 -> T3`), detección de robo por reuso de token rotado (`T1`) con revocación completa e inmediata de toda la cadena descendiente (`T1`, `T2`, `T3` con `revoked_at IS NOT NULL` antes de responder `401`) y atributos de cookie `HttpOnly`, `SameSite=Lax`, `Path=/api/v1/auth` y `Secure` activo en `APP_ENV=production`.
    - Endurecimiento de `/ws`: rechazo con `1008 Policy Violation` ante tickets reutilizados, tickets vencidos (`> 30 s`), ausencia o tipo inválido del primer cuadro JSON `auth`, y presencia de `?token=<jwt>`, `?access_token=<jwt>`, `?jwt=<jwt>`, `?authorization=<jwt>` o cualquier parámetro con forma de JWT, con **cero** fuga de JWTs o tickets en logs de Python.
    - Fronteras RBAC e IDOR en REST y `/mcp`: aislamiento de `DELETE /api/v1/auth/sessions/{id}` (`404` cruzado), aislamiento de PATs entre `ADMIN` y `OWNER`/otros `ADMIN` (`403` en revocación/delegación, ausencia de `plain_token`/`token_hash` en listados y ausencia de `password_hash` en `GET /api/v1/users`), bloqueo estricto `403`/`422` de `WAITER` y `CASHIER` en todos los endpoints financieros/administrativos y herramientas MCP restringidas, aislamiento cruzado de `confirm_action` y `cancel_pending_action` (`ACTION_NOT_FOUND` para otros usuarios), revalidación de rol al confirmar tras degradación (`CASHIER -> WAITER`), y respuesta inmediata `503 MCP_DISABLED` con el *kill switch* `business_settings.mcp_enabled = false`.
    - Resistencia a inyección SQL y XSS almacenado: consultas 100 % parametrizadas en SQLAlchemy (cero inyección en `login`, `audit-logs?action=...`, `lookup`, `orders` y `gonrod-mcp`), ausencia de `dangerouslySetInnerHTML`/`innerHTML` en React, respuestas REST estrictamente `application/json`, escape HTML íntegro (`html.escape`) en `backend/app/modules/reporting/formatter.py` para mensajes salientes de Telegram, redacción de `SENSITIVE_KEYS` en errores `422` y redacción `[REDACTED]` del token de Telegram ante errores HTTP/red.
- **Flujo Crítico E2E + Aislamiento CSS `@media print` (`tests/e2e/test_critical_pos_to_cash_flow.py` contra stack vivo):** `2 passed`, `2 failed` (correspondientes exactamente a las 2 pruebas rojas de reproducción `QA-02` y `QA-05`).
  - Flujo crítico extremo a extremo aprobado: login UI -> `/ws?ticket=<opaque>` sin JWT en URL ni tokens en `localStorage`/`sessionStorage` -> apertura de tienda `S/ 50.00` -> pedido `TAKEOUT` en `<= 3` interacciones con `cash_received = 50.00` y `change_via_yape = 12.00` -> estado `"Sin imprimir"`, Comanda 58 mm sin precios y Nota de Cliente 58 mm con sello `PAGADO` -> marcado como impreso -> cuadre exacto en tiempo real (`+S/ 50.00` efectivo físico, `-S/ 12.00` Yape neto, `-1` masa FIFO, `-1` caja, `-250 g` queso) y limpieza secuencial A4 vs. 58 mm tras `afterprint`.

---

## 2. Hallazgos Asignados a `backend`

### `QA-03` — Fragmentación de mensajes `> 4000` caracteres corta etiquetas HTML abiertas y provoca error `HTTP 400` en Telegram
- **ID:** `QA-03`
- **Severidad:** **Alto (Bloqueante)**
- **Rol responsable:** `backend`
- **Archivo y línea exacta:** `backend/app/modules/reporting/telegram_client.py:21-51` (`_split_message`), invocado con `parse_mode="HTML"` desde `backend/app/modules/reporting/telegram_client.py:74,89,101`.
- **Causa raíz:** `_split_message` divide mensajes que superan `TELEGRAM_MAX_MESSAGE_LENGTH` (`4000` caracteres) acumulando líneas o cortando tajadas crudas (`line[start : start + max_length]` en `telegram_client.py:37`) sin rastrear la pila de etiquetas HTML abiertas (`<b>`, `<code>`, `<i>`, `<pre>`) ni proteger entidades escapadas (`&amp;`, `&lt;`, `&#x27;`). Cuando un elemento HTML abarca el corte entre fragmentos, el primer fragmento se envía con una etiqueta sin cerrar y el siguiente con una etiqueta de cierre huérfana, lo que ocasiona que Telegram Bot API rechace la petición con `HTTP 400 Bad Request` (`can't parse entities: Can't find end of <b>`) y eleve `TelegramDeliveryError`.
- **Criterio de corrección verificable:**
  1. Cuando `parse_mode.upper() == "HTML"`, fragmentar sin cortar nunca dentro de una etiqueta `<...>` ni dentro de una entidad HTML `&...;`.
  2. Antes de emitir un fragmento con etiquetas HTML aún abiertas, cerrar las etiquetas activas en orden LIFO al final del fragmento (respetando el tope total de `4000` caracteres incluidos los cierres) y reabrirlas en orden FIFO al inicio del siguiente fragmento.
  3. Mantener intacto el comportamiento para mensajes `<= 4000` caracteres y conservar las pruebas unitarias existentes de `tests/unit/`.
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/integration/test_scheduler_and_mcp_guardrails.py -k test_audit_telegram_client_html_fragmentation_preserves_open_tags
  ```

### `QA-04` — `confirm_pending_action` omite `session.commit()` propio y carece de `SAVEPOINT`, revirtiendo `used_at` en ejecuciones idempotentes
- **ID:** `QA-04`
- **Severidad:** **Alto (Bloqueante)**
- **Rol responsable:** `backend`
- **Archivo y línea exacta:** `backend/app/mcp_server/confirmation.py:394-455` (`confirm_pending_action`, específicamente `líneas 417-446`) y `backend/app/mcp_server/confirmation.py:268-270` (`request_or_execute_confirmed_action`), en interacción con `backend/app/modules/orders/service.py:156-162`.
- **Causa raíz:**
  1. En `confirm_pending_action`, `repo.atomic_claim(...)` (`UPDATE mcp_pending_actions SET used_at = :now ... RETURNING *`) comparte la misma `AsyncSession` que `handler.executor(...)` y la ruta exitosa (`líneas 422-455`) **nunca invoca `await session.commit()`**, asumiendo que todo `executor` confirmará la transacción por su cuenta. Cuando `OrderService.create_order` recibe un `client_operation_id` ya existente (`orders/service.py:156-162`), retorna `(detail, False)` sin ejecutar `session.commit()`; al salir del bloque `async with open_mcp_session()`, la sesión sin confirmar descarta el `UPDATE` de `atomic_claim`, dejando `mcp_pending_actions.used_at = NULL` en PostgreSQL pese a haber devuelto `"status": "EXECUTED"` (permitiendo reutilizar un `pending_action_id` ya consumido).
  2. Cuando `handler.executor(...)` lanza una excepción de dominio, `await session.rollback()` (`confirmation.py:429`) revierte toda la transacción —deshaciendo también `atomic_claim` y liberando el bloqueo de fila— antes de ejecutar `await repo.mark_used(...)` + `await session.commit()` (`líneas 431-432`), abriendo una ventana de concurrencia innecesaria por no envolver la mutación de dominio en un `SAVEPOINT`.
- **Criterio de corrección verificable:**
  1. Aislar la llamada a `handler.executor(...)` dentro de un `SAVEPOINT` (`async with session.begin_nested():`) después de reclamar `atomic_claim` (o confirmar de forma garantizada al cierre de `confirm_pending_action` y de la rama `ELICITATION`), asegurando un `await session.commit()` explícito en la ruta exitosa incluso si el servicio de dominio resolvió por idempotencia sin hacer `commit` interno.
  2. Si el bloque `begin_nested()` lanza una excepción de negocio, revertir únicamente el `SAVEPOINT` de dominio conservando el reclamo `used_at = now` y confirmar con `await session.commit()` antes de propagar la excepción.
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/integration/test_scheduler_and_mcp_guardrails.py -k test_audit_confirm_action_idempotent_create_order_persists_used_at
  ```

### `QA-07` — `configure_logging` no silencia `httpcore` en nivel `DEBUG`, exponiendo la ruta `/bot<TELEGRAM_BOT_TOKEN>/sendMessage` si se activa `LOG_LEVEL=DEBUG`
- **ID:** `QA-07`
- **Severidad:** **Bajo (No bloqueante — Defensa en profundidad AppSec)**
- **Rol responsable:** `backend`
- **Archivo y línea exacta:** `backend/app/core/logging.py:5-16` (específicamente `líneas 15-16`).
- **Causa raíz:** `configure_logging` fija `logging.getLogger("uvicorn.access").setLevel(logging.WARNING)` y `logging.getLogger("httpx").setLevel(logging.WARNING)`, pero omite fijar el logger interno de transporte `httpcore` (`httpcore.http11` / `httpcore.connection`). Como Telegram Bot API exige enviar `TELEGRAM_BOT_TOKEN` dentro del *path* HTTP (`/bot<TELEGRAM_BOT_TOKEN>/sendMessage`), si un operador habilita temporalmente `LOG_LEVEL=DEBUG`, `httpcore` queda en nivel efectivo `DEBUG` (`10`) y escribe en `stdout` las trazas de bajo nivel con la ruta completa que contiene el token secreto (además de cabeceras salientes de `LookupService`).
- **Criterio de corrección verificable:**
  1. Fijar explícitamente `logging.getLogger("httpcore").setLevel(logging.WARNING)` dentro de `configure_logging` en `backend/app/core/logging.py`.
  2. Verificar que tras invocar `configure_logging("DEBUG")`, `logging.getLogger("httpcore").getEffectiveLevel()` sea `>= logging.WARNING` (`30`).
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/integration/test_appsec_phase_b.py -k test_audit_debug_logging_pins_httpcore_to_prevent_bot_token_url_leak
  ```

### Nota de Seguimiento (`backend` en coordinación con `devops`) — Formalización de `playwright`
- Durante la auditoría de Handoff `10` se aprobó instalar `playwright==1.66.1` únicamente dentro del entorno virtual local `.venv/` (parametrizado por `E2E_BROWSER_CHANNEL`, con fallback `"msedge"` en desarrollo local) sin editar manifiestos para respetar la frontera `disallowed_write` de `qa-auditor`.
- Al abrir la rama de remediación de `backend` / `devops`, formalizar `playwright>=1.66.1,<2.0.0` en el grupo `dev` de `backend/pyproject.toml` y registrar su aprobación en `docs/reference/tech-stack.md` conforme a `AGENTS.md` Sec. 3.5 y Sec. 4.

---

## 3. Hallazgos Asignados a `frontend-ui`

### `QA-02` — Cancelación prematura de `requestAnimationFrame` en `useThermalPrint` anula los botones directos `Imprimir Comanda` e `Imprimir Nota Cliente`
- **ID:** `QA-02`
- **Severidad:** **Alto (Bloqueante)**
- **Rol responsable:** `frontend-ui`
- **Archivo y línea exacta:** `frontend/src/printing/useThermalPrint.ts:65-73` (afectando los botones directos de `frontend/src/features/pos/PosPage.tsx:506,514` y `frontend/src/features/pos/ActiveOrdersBoard.tsx:480,489`).
- **Causa raíz:** El `useEffect` de disparo automático (`useThermalPrint.ts:65-73`) llama sincrónicamente a `setPendingPrintTrigger(false)` (`línea 68`), programa `const rafId = window.requestAnimationFrame(() => runWindowPrint())` (`líneas 69-71`) y devuelve `() => window.cancelAnimationFrame(rafId)` (`línea 72`) teniendo `pendingPrintTrigger` en su arreglo de dependencias (`línea 73`). Bajo cadencia estándar de pantalla VSync de 60 Hz (`~16.67 ms` por cuadro), React procesa y confirma el re-render de `pendingPrintTrigger = false` vía `MessageChannel` en `~1 ms` (antes del siguiente *tick* de `requestAnimationFrame`), ejecutando la función de limpieza del efecto anterior que cancela `rafId` y suprime por completo `window.print()`.
- **Criterio de corrección verificable:**
  1. Evitar que el *reset* de `pendingPrintTrigger` dispare la limpieza que cancela el `rafId` en vuelo (por ejemplo, ejecutando `setPendingPrintTrigger(false)` dentro del *callback* de `requestAnimationFrame` justo antes de `runWindowPrint()`, o gestionando el `rafId` en un `useRef` limpiado únicamente al desmontar el componente o al encolar un nuevo trabajo).
  2. Garantizar que el portal `.thermal-print-portal` ya haya renderizado el ticket de `activeJob` en el DOM antes de invocar `window.print()` y que un clic directo en `Imprimir Nota Cliente` o `Imprimir Comanda` invoque `window.print()` exactamente `1` vez bajo cadencia VSync de 60 Hz (`16 ms`).
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/e2e/test_critical_pos_to_cash_flow.py -k test_audit_direct_thermal_print_buttons_invoke_window_print
  ```
  *(Ejecutar tras reconstruir/actualizar los estáticos de `frontend` servidos por la instancia objetivo `E2E_BASE_URL`).*

### `QA-05` — Temporizador fijo `setTimeout(cleanup, 1000)` no cancelado borra clases `body.printing-*` y `@page` dinámico durante impresiones consecutivas o diálogos asíncronos
- **ID:** `QA-05`
- **Severidad:** **Medio (No bloqueante)**
- **Rol responsable:** `frontend-ui`
- **Archivo y línea exacta:** `frontend/src/printing/useThermalPrint.ts:43-63` (`window.setTimeout(cleanup, 1000)` en `línea 62`) y `frontend/src/features/reports/MonthlyReportPage.tsx:111-132` (`window.setTimeout(cleanup, 1000)` en `línea 131`).
- **Causa raíz:** Tanto `useThermalPrint` como `MonthlyReportPage` registran un `window.setTimeout(cleanup, 1000)` de respaldo sin guardar el identificador del temporizador ni ejecutar `window.clearTimeout(...)` cuando se dispara `afterprint` o cuando inicia un segundo trabajo de impresión. Si el cajero imprime Comanda y enseguida Nota de Cliente (`< 1 s`), el temporizador huérfano del primer trabajo se dispara a mitad del segundo y elimina `body.printing-thermal-58mm` y `#gonrod-dynamic-print-page`; asimismo, en navegadores con vista previa asíncrona no bloqueante (`> 1 s`, como Android Chrome), el temporizador destruye las reglas de impresión mientras el cuadro de diálogo sigue abierto.
- **Criterio de corrección verificable:**
  1. Mantener referencia al temporizador/estado de impresión activo y cancelarlo explícitamente (`clearTimeout`) dentro de `cleanup()` al recibir `afterprint`, al desmontar y antes de iniciar cualquier nuevo trabajo 58 mm o A4.
  2. No ejecutar la limpieza forzada por tiempo mientras la vista previa de impresión siga activa; apoyarse en `afterprint` (y, como respaldo seguro para navegadores móviles que omitan `afterprint`, en el retorno de foco a `window` cuando `window.matchMedia('print').matches` sea `false`).
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/e2e/test_critical_pos_to_cash_flow.py -k test_audit_print_timer_does_not_clobber_active_or_rapid_second_print
  ```
  *(Ejecutar tras reconstruir/actualizar los estáticos de `frontend` servidos por la instancia objetivo `E2E_BASE_URL`).*

---

## 4. Hallazgos Asignados a `devops`

### `QA-01` — `Caddyfile` filtra `request>uri_query` (campo inexistente en Caddy 2) y expone `?ticket=` / `?token=` en claro en `request>uri`
- **ID:** `QA-01`
- **Severidad:** **Alto (Bloqueante)**
- **Rol responsable:** `devops`
- **Archivo y línea exacta:** `deploy/caddy/Caddyfile:8-19` (específicamente `deploy/caddy/Caddyfile:13`: `request>uri_query delete`).
- **Causa raíz:** El serializador `http.log.access` de Caddy 2 registra la ruta completa con su *query string* dentro del campo JSON `request>uri` (ej. `"/ws?ticket=<opaque>"`) y **no genera** ningún campo `request>uri_query`. En consecuencia, `request>uri_query delete` es un *no-op* silencioso: mientras `Authorization`, `Cookie` y `Set-Cookie` sí se eliminan, cualquier parámetro en la URL (`/ws?ticket=...` o un intento erróneo `?token=<jwt>`) queda registrado en texto claro en `stdout` del contenedor Caddy, incumpliendo el contrato de sanitización de `docs/handoffs/09-devops-containers-deploy-and-backups.md` y `ADR-002` Sec. 4.
- **Criterio de corrección verificable:**
  1. Eliminar `request>uri_query delete` en `deploy/caddy/Caddyfile` y aplicar un filtro nativo de Caddy 2 sobre `request>uri` (la imagen `caddy:2-alpine` incluye `caddy.logging.encoders.filter.query` y `caddy.logging.encoders.filter.regexp`; por ejemplo, eliminar la query con `request>uri regexp \?.*$ ""` o redactar parámetros sensibles/todos mediante `request>uri query { ... }`).
  2. Validar la sintaxis con `caddy validate --config /etc/caddy/Caddyfile` dentro de `caddy:2-alpine` y comprobar en `docker logs` que una petición `GET /api/v1/health?ticket=probe_secret&token=jwt_secret` no expone `probe_secret` ni `jwt_secret` en `"uri"`.
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/integration/test_appsec_phase_b.py -k test_audit_caddyfile_redacts_query_string_in_access_logs
  ```

### `QA-06` — Scripts `deploy/backup/backup.sh` y `deploy/backup/restore.sh` contienen saltos de línea `CRLF` incompatibles con Linux y falta `.gitattributes`
- **ID:** `QA-06`
- **Severidad:** **Medio (No bloqueante)**
- **Rol responsable:** `devops`
- **Archivo y línea exacta:** `deploy/backup/backup.sh:1` (`102` líneas con `CRLF`) y `deploy/backup/restore.sh:1` (`93` líneas con `CRLF`), más ausencia de `.gitattributes` en la raíz del repositorio.
- **Causa raíz:** Al no existir un archivo `.gitattributes` que fije `eol=lf` para scripts POSIX, los *checkouts* en estaciones con `core.autocrlf=true` convierten `deploy/backup/backup.sh` y `deploy/backup/restore.sh` a `CRLF` (`\r\n`). Al copiarse o montarse en un host Linux (Oracle Cloud Ubuntu / Alpine), el *shebang* `#!/usr/bin/env bash\r` falla inmediatamente con `env: 'bash\r': No such file or directory` (`exit 127`), inhabilitando el cron de respaldos cifrados y la restauración.
- **Criterio de corrección verificable:**
  1. Incorporar `.gitattributes` en la raíz del repositorio forzando `*.sh text eol=lf` (recomendado extender a `Dockerfile*` y `Caddyfile`).
  2. Renormalizar `deploy/backup/backup.sh` y `deploy/backup/restore.sh` a `LF` puro (`0` bytes `\r\n`) y validar `bash -n deploy/backup/backup.sh` y `bash -n deploy/backup/restore.sh`.
- **Comando exacto de la prueba roja que debe pasar a verde:**
  ```bash
  pytest tests/integration/test_appsec_phase_b.py -k test_audit_shell_scripts_use_lf_line_endings
  ```

### Nota de Seguimiento (`devops` en coordinación con `backend`) — Manifiestos E2E y `docs/reference/tech-stack.md`
- Una vez que `backend` incorpore `playwright>=1.66.1,<2.0.0` en `backend/pyproject.toml`, sincronizar `docs/reference/tech-stack.md` y evaluar si se documenta en `README.md` la variable `E2E_BROWSER_CHANNEL` (`msedge` por defecto en desarrollo local sin descargas adicionales; `chromium` en entornos Linux/CI).

---

## 5. Criterio Global de Desbloqueo (Compuerta de Re-Auditoría QA)
Para cambiar el veredicto de `BLOQUEADO` a `APROBADO` y habilitar la integración hacia `main`:
1. Los roles `backend`, `frontend-ui` y `devops` deben resolver como mínimo los **4 hallazgos Altos (`QA-01`, `QA-02`, `QA-03`, `QA-04`)** —y preferentemente también los 3 hallazgos Medios/Bajos (`QA-05`, `QA-06`, `QA-07`)— dentro de sus respectivas fronteras de escritura.
2. Tras reconstruir el stack Docker (`docker compose up --build -d`), la re-ejecución completa debe arrojar **0 fallos** en:
   - `ruff check backend tests migrations`
   - `pytest tests/unit`
   - `pytest tests/integration`
   - `npm --prefix frontend run build` y `npm --prefix frontend test`
   - `pytest tests/e2e`
