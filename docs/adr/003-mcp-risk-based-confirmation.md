# ADR-003: Confirmación Diferenciada por Riesgo y Guardia Anti-Alucinación en `gonrod-mcp`

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Patrones de Diseño y Aplicación

## 1. Contexto
`gonrod-mcp` permite operar el negocio por voz o texto desde clientes IA externos. Un modelo de lenguaje puede malinterpretar montos, variedades o métodos de pago, reintentar llamadas ante latencia o encadenar autónomamente dos herramientas consecutivas (`prepare_*` seguida de `confirm_*`) en milisegundos dentro del mismo turno sin esperar la aprobación real de la persona usuaria. Al mismo tiempo, durante el despacho en cocina o mostrador, exigir confirmación de dos pasos para marcar como `READY` o `DELIVERED` un pedido inequívoco degradaría innecesariamente la agilidad operativa.

## 2. Decisión
1. **Separación estricta de herramientas por nivel de riesgo:**
   - **Lectura pura (ejecución inmediata):** Resúmenes de caja diaria, stock de masas/lotes/cajas/ingredientes, `get_monthly_report(year, month)`, búsqueda de candidatos para conciliación Yape, consulta de recordatorios pendientes y consulta de `DNI`/`RUC` mediante `LookupService`.
   - **Transición operativa acotada (`READY` / `DELIVERED`):** Ejecución directa permitida **únicamente** cuando la búsqueda sobre los pedidos activos del `business_date` en curso arroje **exactamente 1 coincidencia inequívoca** que satisfaga todos los atributos e ítems indicados en la solicitud (ej. `#ticket`, nombre de cliente y/o composición exacta). Si existen `0` coincidencias, `>= 2` pedidos candidatos o cualquier discrepancia parcial con los ítems mencionados, el servidor no muta el estado y exige aclaración o confirmación explícita.
   - **Mutaciones financieras, de inventario o destructivas (confirmación obligatoria en el chat IA):** Creación o anulación de pedidos, registro de pagos o reclasificación Yape, aplicación de descuentos, egresos, recepción o extensión de lotes de masa, movimientos de cajas, compra/reconciliación de moldes de queso, mermas y recordatorios de boleta/factura.
2. **Protocolo dual de confirmación en servidor (100% dentro del cliente IA):**
   - **Vía primaria (`elicitation` nativo MCP):** Si la sesión del cliente MCP declara capacidad de `elicitation`, la herramienta presenta el resumen exacto del impacto contable/físico mediante `ctx.elicit()` y ejecuta la transacción únicamente tras recibir aceptación explícita del usuario.
   - **Vía de respaldo determinista (`prepare_* -> confirm_action`):** Si el cliente no soporta `elicitation` (o para clientes que invocan explícitamente preparación), la operación inserta un borrador en `mcp_pending_actions` con `preview_summary`, `payload` validado, expiración corta (`expires_at = NOW() + 5 min`) y ventana mínima anti-bucle (`cooldown_until = NOW() + business_settings.mcp_confirm_cooldown_seconds`, por defecto 4 segundos).
   - **Consumo atómico de un solo uso:** `confirm_action(action_id)` reclama el borrador mediante una única sentencia atómica:
     `UPDATE mcp_pending_actions SET used_at = NOW() WHERE id = :id AND user_id = :uid AND used_at IS NULL AND expires_at > NOW() AND cooldown_until <= NOW() RETURNING *`.
     Si se invoca antes de `cooldown_until`, responde con error de guardia temporal indicando que debe mostrar primero el resumen al usuario y esperar su respuesta en el siguiente turno; si ya fue usado o expiró, rechaza sin efectos secundarios.

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Confirmación contenida íntegramente en la interfaz conversacional del cliente IA sin obligar a cambiar a Telegram o a la PWA.
  - Garantía a nivel de base de datos contra doble ejecución (*idempotencia fuerte*) y bloqueo efectivo contra auto-confirmación instantánea por bucles agénticos.
  - Fluidez operativa para avanzar comandas `READY`/`DELIVERED` cuando la referencia verbal es unívoca.
- **Qué se sacrifica:**
  - Persistencia temporal de borradores en `mcp_pending_actions` (requiere purga periódica de registros vencidos desde el *scheduler*) y dos viajes de red en clientes IA que aún no soporten `elicitation`.

## 4. Consecuencias e Invariantes
- Ninguna herramienta en `mcp_server/` escribe SQL propio: una vez superada la compuerta de confirmación, delega la ejecución al método transaccional correspondiente de `modules/*/service.py` pasando `source_channel = 'MCP'` para que quede auditado en `audit_logs` y dispare los *broadcasts* WebSocket hacia la PWA.
- Al registrar pedidos o recordatorios de comprobantes con `DNI`/`RUC` desde `gonrod-mcp` sin nombre explícito, los servicios de dominio invocan internamente `LookupService` bajo el mismo contrato y caché que REST.
