# ADR-005: *Scheduler* Híbrido Idempotente Multi-Alerta y Canal Telegram Unidireccional

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Aplicación y Patrones de Diseño

## 1. Contexto
El negocio necesita recibir resúmenes diarios (al cerrar tienda o en horarios fijos matutinos/nocturnos), un resumen mensual extendido el día 1 de cada mes y alertas operativas (stock negativo, lotes de masa vencidos o abiertos en pausa, cajas bajas e ingredientes con stock bajo), sin incurrir en costos por plantillas de WhatsApp Business API, sin duplicar mensajes cada 60 segundos, respetando días no laborables y periodos de cierre temporal (Modo Pausa), y garantizando que el reporte nocturno salga incluso si olvidaron pulsar "Cerrar tienda".

## 2. Decisión
1. **Telegram Bot estrictamente saliente (unidireccional):** Integrar Telegram únicamente mediante peticiones HTTPS `POST sendMessage` salientes desde el backend. No exponer *webhooks* entrantes ni ejecutar *long polling* de comandos; toda interacción bidireccional ocurre en la PWA o en `gonrod-mcp`.
2. **Idempotencia fuerte en PostgreSQL (`report_deliveries`):**
   - Definir restricción única `UNIQUE (delivery_type, business_date, slot_key)` cubriendo los 6 tipos de entrega:
     `DAILY_SCHEDULED`, `MONTHLY_SUMMARY`, `NEGATIVE_STOCK_ALERT`, `DOUGH_EXPIRY_ALERT`, `LOW_BOX_ALERT` y `LOW_INGREDIENT_ALERT`.
   - Antes de invocar la API de Telegram, el *scheduler* reclama el envío insertando el registro en estado `PENDING` (`INSERT ... ON CONFLICT DO NOTHING`), actualizándolo a `SENT` (con `telegram_message_id`) o `FAILED` (con `error_detail` y política controlada de reintento con *backoff* para errores de red transitorios, sin generar nuevas claves).
3. **Reglas de disparo híbrido, autocierre `AUTO_TIMEOUT` y silenciamiento:**
   - **Cierre híbrido (`HYBRID_CLOSE`):** Si existe una sesión cerrada manualmente en el `business_date` actual y ya transcurrió `closed_at + post_close_grace_minutes`, dispara el slot `CLOSING`. Si no se cerró manualmente, al cumplirse `reference_close_time + post_close_grace_minutes` el *scheduler* autocierra cualquier `store_session` abierta marcando `close_type = 'AUTO_TIMEOUT'` (excluida de futuras métricas de horario promedio real) y dispara el mismo `slot_key = 'CLOSING'` (garantizando un único envío).
   - **Días no laborables y Modo Pausa:** Si existe una fila activa en `store_pauses` (`ended_at IS NULL`), se silencian todos los reportes diarios y alertas periódicas de stock negativo/bajo (excepto el resumen mensual del día 1 si hubo actividad en el mes cerrado). En un día incluido en `non_working_days`, no corren reportes diarios ni `AUTO_TIMEOUT` salvo que se haya abierto manualmente una `store_session` o registrado actividad en ese `business_date`.
   - **Franja horaria para alertas operativas:** Las alertas recurrentes (`NEGATIVE_STOCK_ALERT` cada `negative_stock_alert_hours` [6–8 h] con `slot_key` por ventana horaria, así como alertas diarias de lotes vencidos o stock mínimo de cajas/ingredientes) solo se emiten cuando la hora local `America/Lima` se encuentra dentro de `[reference_open_time, reference_close_time]`.
4. **Contenido accionable de cierre:** El reporte diario de cierre incluye desglose monetario (por `payments.business_date`), efectivo esperado con caja chica, vueltos Yape, lista secuencial de Yapes `PENDING` de verificación, pedidos del turno en `payment_status IN ('PENDING', 'PARTIAL')`, pizzas que permanecen `AVAILABLE` en `resellable_items`, egresos, consumo propio, estado de lotes FIFO/cajas/ingredientes y recordatorios de boleta/factura pendientes.

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Costo operativo S/ 0, superficie de ataque entrante nula desde Telegram y eliminación matemática de *spam* o reportes duplicados tras reinicios de contenedor.
  - Resiliencia ante olvidos humanos al cerrar turno sin contaminar la estadística histórica de horarios reales de atención.
- **Qué se sacrifica:**
  - Latencia máxima de hasta 60 segundos respecto al minuto exacto programado (irrelevante para reportes operativos y alertas de inventario).

## 4. Consecuencias e Invariantes
- Ningún fallo de red hacia la API de Telegram puede abortar ni hacer *rollback* de una transacción de venta, pago o cierre manual de tienda; la entrega a Telegram ocurre de forma desacoplada vía el registro en `report_deliveries`.
