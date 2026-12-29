# ADR-001: Monolito Modular en Proceso Único (`--workers 1`) y Despliegue Progresivo

- **Estado:** Aprobado
- **Fecha:** 2026-12-28
- **Nivel de abstracción:** Sistemas

## 1. Contexto
El sistema `gonrod` requiere exponer simultáneamente cuatro capacidades de servidor:
1. API REST (`/api/v1/*`) para operación principal desde la PWA (laptop Windows y móvil Android).
2. Servidor MCP (`/mcp`, `gonrod-mcp`) para consultas y operaciones asistidas desde clientes MCP externos.
3. Hub de WebSockets (`/ws`) para sincronizar pedidos, caja, sesiones de tienda, pool revendible y *badges* de stock en tiempo real.
4. *Scheduler* periódico (ciclo de 60 s) para reportes automáticos vía Telegram, alertas operativas y autocierre técnico de sesiones olvidadas (`AUTO_TIMEOUT`).

Además, necesita consultar documentos de identidad (`DNI` / `RUC`) contra la API externa Decolecta sin bloquear la toma de pedidos ante latencia o caída de red, todo ejecutándose en un VPS gratuito (Oracle Cloud Free Tier) con presupuesto operativo objetivo de S/ 0.

## 2. Decisión
1. **Monolito Modular en proceso único:** Implementar un único servicio backend en Python (`FastAPI` + `FastMCP` + WebSockets nativos + tarea asíncrona de *scheduler* gestionada en el `lifespan` de FastAPI), ejecutado obligatoriamente con `uvicorn app.main:app --workers 1`.
2. **Acoplamiento en memoria controlado:** Montar `gonrod-mcp` como sub-aplicación ASGI sobre el mismo proceso para que las herramientas MCP invoquen directamente la capa `modules/*/service.py` sin serialización HTTP intermedia. Mantener el registro de conexiones WebSocket, los tickets efímeros de conexión (`/ws`) y el bucle del *scheduler* en memoria sin introducir Redis ni Celery en el MVP.
3. **Proxy Decolecta con caché persistente:** Encapsular las consultas `DNI`/`RUC` en un módulo interno `lookup` (`LookupService`) con timeout estricto de 3.5 s, caché en PostgreSQL (`document_lookups` con `UNIQUE (document_type, document_number)`) y *fallback* manual no bloqueante, accesible tanto desde controladores REST como desde servicios invocados por `gonrod-mcp`.
4. **Infraestructura y fronteras operativas:** Desplegar mediante Docker Compose detrás de Caddy (TLS automático con Let's Encrypt y servicio de estáticos de la PWA), respaldar PostgreSQL cada noche con `pg_dump` comprimido, cifrado y sincronizado vía `rclone` hacia Google Drive (retención rotativa de 10 copias), y documentar la operación y recuperación en `README.md` y `docs/architecture/runbook.md`.

## 3. Trade-offs (Compromisos Arquitectónicos)
- **Qué se gana:**
  - Consumo mínimo de memoria RAM y CPU al evitar contenedores adicionales de mensajería (*brokers*) o múltiples procesos Python.
  - Consistencia inmediata entre mutaciones originadas en REST o MCP y notificaciones WebSocket hacia todos los dispositivos conectados del local.
  - Despliegue, monitoreo (`/api/v1/health`, logs por `stdout`/`stderr`) y respaldo simples de mantener por un equipo reducido.
- **Qué se sacrifica:**
  - Escalabilidad horizontal multi-proceso dentro del mismo host: levantar `--workers > 1` fragmentaría las salas WebSocket, invalidaría tickets `/ws` en memoria y dispararía múltiples instancias concurrentes del *scheduler* (aunque la base de datos protege la idempotencia de envíos).
  - Reinicios del contenedor cortan brevemente las conexiones WebSocket activas (mitigado con reconexión automática con *backoff* exponencial en la PWA).

## 4. Consecuencias e Invariantes
- `Dockerfile.backend` y `docker-compose*.yml` deben fijar explícitamente `--workers 1` y documentar la prohibición de incrementarlo sin antes externalizar `ws_manager`, `ws_tickets` y `scheduler` a un *broker* compartido.
- Ningún módulo puede importar `repository.py` de otro módulo; la colaboración cruzada ocurre exclusivamente entre clases de `service.py` compartiendo la misma `AsyncSession` transaccional (*Unit of Work*).
- El módulo `billing_reminders` mantiene una frontera limpia y desacoplada de `orders` para permitir conectar en Fase 2 un emisor electrónico externo (`SEE - Del Contribuyente` / PSE) sin reescribir el núcleo del POS.
