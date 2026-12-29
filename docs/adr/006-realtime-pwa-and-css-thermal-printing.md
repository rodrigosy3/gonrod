# ADR-006: PWA Instalable en Tiempo Real, Contingencia Ligera en IndexedDB e Impresión 58 mm Exclusiva por CSS `@media print`

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Frontend

## 1. Contexto
La operación diaria ocurre principalmente en una laptop con Windows conectada por USB a una impresora térmica de 58 mm, apoyada en simultáneo desde teléfonos Android (Samsung S24 FE) para toma de pedidos, consulta de caja y respaldo operativo. Se requiere registrar pedidos estándar en menos de 3 interacciones, mantener sincronizados ambos dispositivos sin refrescar pantalla, tolerar microcortes de internet sin perder un pedido en armado y emitir dos tipos de tickets internos de 58 mm sin validez tributaria, evitando tanto el mantenimiento de una app móvil nativa como la fragilidad de drivers WebUSB o permisos de cámara QR en el MVP.

## 2. Decisión
1. **PWA única *online-first* sincronizada por WebSockets:**
   - Desarrollar una SPA instalable (`React` + `Vite` + `TypeScript` + `Tailwind CSS` + `vite-plugin-pwa`) con manifiesto completo para instalación independiente en escritorio Windows y Android.
   - Hidratar cambios en vivo mediante el canal `/ws` (pedidos, estado operativo/pago, cuadre de caja, sesiones/pausas, pool `resellable_items` y *badges* sutiles no invasivos de stock negativo o vencimientos, prescindiendo de bandeja de notificaciones *in-app*).
2. **Contingencia acotada en IndexedDB:**
   - Restringir el uso de IndexedDB exclusivamente a: (a) caché local de lectura del catálogo (`products`, `product_variants`, `ingredients`) para carga instantánea, y (b) guardado local de borradores de pedido en curso junto con un `client_operation_id` (`UUID v4`) para reenvío idempotente al recuperar conexión tras microcortes. No implementar sincronización *offline-first* multi-dispositivo de stock ni caja.
3. **Impresión térmica 58 mm exclusivamente vía CSS `@media print` (sin WebUSB ni QR en MVP):**
   - Excluir WebUSB ESC/POS y generación/lectura de códigos QR del alcance del MVP.
   - Renderizar un contenedor dedicado de impresión oculto en pantalla y gobernado por `@media print` (`@page { size: 58mm auto; margin: 0 }`, tipografía monoespaciada/alta legibilidad en blanco y negro puro, sin sombras ni degradados), compatible con el controlador de impresora USB del sistema operativo en Windows y con el servicio nativo de impresión de Android.
   - Estandarizar **2 formatos de ticket**:
     1. **Comanda de Cocina (sin precios):** `#order_number` prominente, fecha/hora, modalidad (`MESA`, `PARA LLEVAR`, `POR RECOGER`, `CONSUMO PROPIO`), `customer_name` opcional, ítems con tamaño, Mitad y Mitad, ingredientes de `Personalizada` o extras, indicador de pan al ajo y notas de cocina.
     2. **Nota de Cliente (opcional / `POR RECOGER`):** Encabezado del local ("Nota de pedido - Sin validez tributaria"), `#order_number`, modalidad, datos opcionales del cliente, detalle valorizado, línea `Descuento global: -S/ X.XX` (cuando `discount_amount > 0`), total final y sello tipográfico de alto contraste **`PAGADO`** o **`PENDIENTE DE PAGO`** (mostrando monto abonado y saldo pendiente cuando `payment_status` es `PENDING` o `PARTIAL`).
   - Desacoplar la persistencia del pedido respecto a la impresión: el pedido nace con `is_printed = false`, mostrando un indicador sutil `"Sin imprimir"` junto al buscador rápido por `#ticket` hasta que el operador confirma la impresión (`PATCH /api/v1/orders/{id}/mark-printed`) o reimprime en cualquier momento.
4. **Reporte Mensual imprimible desde navegador:** Construir la vista dedicada de Reporte Mensual consumiendo agregados SQL deterministas del backend y aplicando hoja `@media print` A4 limpia para exportar a PDF desde el navegador, evitando dependencias pesadas de renderizado PDF en el servidor.

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Cero fricción con permisos USB/Zadig en Windows o restricciones de WebView en Android, manteniendo una única base de código ligera.
  - Resiliencia práctica ante fallos de papel o cancelación del diálogo de impresión gracias al estado `is_printed` y al buscador por `#ticket`.
- **Qué se sacrifica:**
  - Impresión silenciosa sin diálogo del navegador por defecto (aunque en el navegador de la laptop de caja puede habilitarse opcionalmente el flag local `--kiosk-printing` del acceso directo de la PWA sin tocar código).

## 4. Consecuencias e Invariantes
- Toda vista conectada a red debe implementar explícitamente los 4 estados obligatorios (**Carga**, **Vacío**, **Error** con acción de reintentar, y **Éxito**), y los datos simulados (*mocks*) jamás pueden activarse como *fallback* automático ante error HTTP (solo bajo `VITE_USE_MOCKS=true` en desarrollo).
